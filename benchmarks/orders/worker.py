"""Evaluate the frozen three sequences with gold operator context, local only."""

from __future__ import annotations

import json
import sys
import tempfile
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from app.domain import Order, check_order
from app.excel import read_catalog, read_mapping
from app.llm import prompt_version
from app.settings import Settings
from app.store import Store
from app.worker import process_one
from scripts.evaluation_report import issue_codes, summarize

ROOT = Path(__file__).resolve().parent
BASE = datetime.fromisoformat("2026-12-10T10:00:00+01:00")


def canonical(value: Order | None) -> tuple | None:
    if value is None:
        return None
    return (
        value.delivery_date,
        tuple(sorted((line.sku, line.quantity, line.unit) for line in value.lines)),
    )


def main() -> None:
    output = Path(sys.argv[1])
    settings = replace(Settings.from_env(), debounce=0, max_wait=0)
    expected_instructions = (
        (ROOT / "action-clarification-v1.txt").read_text(encoding="utf-8").strip()
        if sys.argv[2:] == ["--clarification"]
        else ""
    )
    if (
        settings.ai_provider != "llama_cpp"
        or settings.ai_base_url != "http://127.0.0.1:8080/v1"
        or settings.model != "qwen3.5-4b"
        or settings.fallback
        or settings.auto_accept
        or settings.demo
        or settings.extra_instructions != expected_instructions
        or settings.max_output_tokens != 2000
        or settings.ai_timeout_seconds != 120
    ):
        raise RuntimeError("Expected the isolated local benchmark profile.")
    settings.validate_provider()
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    sequences = [
        json.loads(line)
        for line in (ROOT / "fixtures" / "paired-local-worker-3.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    output.mkdir()
    rows: list[dict[str, Any]] = []
    with (
        (output / "cases.jsonl").open("x", encoding="utf-8") as stream,
        httpx.Client(
            timeout=httpx.Timeout(settings.ai_timeout_seconds, connect=10),
            follow_redirects=False,
            trust_env=False,
        ) as client,
    ):
        for sequence in sequences:
            with tempfile.TemporaryDirectory(dir=output) as scratch:
                store = Store(Path(scratch) / "orders.sqlite3")
                customer = f"synthetic-{sequence['sequence_id']}"
                failed = False
                for index, turn in enumerate(sequence["turns"], 1):
                    expected = check_order(Order.model_validate(turn["order"]), catalog)
                    case_id = f"{sequence['sequence_id']}-turn-{index}"
                    row: dict[str, Any] = {
                        "case_id": case_id,
                        "category": "worker_sequence",
                        "expected_intent": turn["intent"],
                        "expected_order": expected.model_dump(),
                        "expected_review": bool(turn.get("expected_review", False)),
                        "actual_intent": None,
                        "proposed_order": None,
                        "intent_exact": False,
                        "order_exact": False,
                        "exact": False,
                        "review": True,
                        "issue_codes": ["prior_worker_failure"],
                        "error": "prior_worker_failure",
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "seconds": 0.0,
                        "extraction": None,
                        "last_phase": None,
                    }
                    if not failed:
                        stamp = int(BASE.timestamp()) + index * 600
                        messages = [
                            (f"{case_id}-message-{i}", customer, text, stamp + i)
                            for i, text in enumerate(turn["messages"])
                        ]
                        if store.ingest(messages) != len(messages):
                            raise RuntimeError("Synthetic messages were not queued.")
                        started = time.monotonic()
                        if not process_one(store, settings, catalog, client):
                            raise RuntimeError("Worker did not claim a ready batch.")
                        job = store.list_rows(
                            "SELECT id,state,proposed,issues,result FROM jobs ORDER BY id DESC LIMIT 1"
                        )[0]
                        record = json.loads(job["result"]) if job["result"] else {}
                        extraction = record.get("extraction") or {}
                        if extraction and record.get(
                            "prompt_version"
                        ) != prompt_version(settings):
                            raise RuntimeError("Unexpected worker prompt version.")
                        actual = extraction.get("intent")
                        # Synthetic-only private report. The worker's persisted
                        # extraction is masked, unlike direct evaluation capture.
                        events = store.list_rows(
                            "SELECT phase,data FROM flow_events WHERE job_id=? ORDER BY id",
                            (job["id"],),
                        )
                        row["extraction"] = extraction or None
                        for event in events:
                            if event["phase"] == "failed":
                                row["failure_code"] = json.loads(event["data"]).get(
                                    "code"
                                )
                            elif event["phase"] != "inference_deferred":
                                row["last_phase"] = event["phase"]
                        proposed = (
                            Order.model_validate_json(job["proposed"])
                            if job["proposed"]
                            else None
                        )
                        issues = json.loads(job["issues"] or "[]")
                        usage = store.list_rows(
                            "SELECT input_tokens,output_tokens FROM usage WHERE job_id=?",
                            (job["id"],),
                        )
                        failed = job["state"] != "review"
                        intent_exact = actual == turn["intent"] and not failed
                        order_exact = (
                            canonical(proposed) == canonical(expected) and not failed
                        )
                        row.update(
                            actual_intent=actual,
                            proposed_order=proposed.model_dump() if proposed else None,
                            intent_exact=intent_exact,
                            order_exact=order_exact,
                            exact=intent_exact and order_exact,
                            review=failed
                            or bool(issues)
                            or (proposed is None and actual != "non_order"),
                            issue_codes=issue_codes(
                                issues, len(extraction.get("ambiguities", []))
                            ),
                            error="inference_not_completed" if failed else None,
                            input_tokens=sum(
                                int(item["input_tokens"]) for item in usage
                            ),
                            output_tokens=sum(
                                int(item["output_tokens"]) for item in usage
                            ),
                            seconds=round(time.monotonic() - started, 4),
                        )
                        if not failed:
                            # Simulated manual approval/correction, not autonomous state propagation.
                            store.resolve(
                                job["id"], expected, "synthetic-evaluation-operator"
                            )
                    rows.append(row)
                    stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                    stream.flush()
    (output / "summary.json").write_text(
        json.dumps(summarize(rows), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
