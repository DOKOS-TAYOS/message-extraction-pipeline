"""Replay M6 v7 synthetic API captures through integrated time extraction."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.providers import OpenAIProvider
from app.time_catalog import load_time_catalog
from app.time_task import extract_time
from app.time_validation import validate_time


class CapturedResponseTransport(httpx.BaseTransport):
    """Return one captured response after verifying the exact request bytes."""

    def __init__(self, expected_request: bytes, response_body: bytes) -> None:
        self.expected_request = expected_request
        self.response_body = response_body
        self.requests = 0

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Check request destination and body, then return the stored response."""
        self.requests += 1
        if self.requests != 1:
            raise RuntimeError("Unexpected second request in offline replay.")
        if (
            request.method != "POST"
            or str(request.url) != "https://api.openai.com/v1/responses"
            or request.read() != self.expected_request
        ):
            raise ValueError("Integrated request differs from the evaluated capture.")
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            content=self.response_body,
            request=request,
        )


def read_json(path: Path) -> dict[str, Any]:
    """Read a JSON object."""
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}.")
    return value


def stable_entries(validation: Any) -> list[dict[str, Any]]:
    """Return the validated entry representation used by the campaign."""
    return [
        {
            "issue_id": item.issue_id,
            "work_date": item.work_date.isoformat(),
            "minutes": item.minutes,
        }
        for item in validation.drafts
    ]


def replay_one(
    campaign: Path,
    dataset: str,
    case: dict[str, Any],
    candidate: dict[str, Any],
) -> dict[str, Any]:
    """Replay one 2.1 response through the integrated application entry point."""
    replay_path = campaign / candidate["replay_file"]
    capture = read_json(replay_path)
    expected_body = capture["request_body_utf8"].encode("utf-8")
    response_body = capture["response_body_utf8"].encode("utf-8")
    transport = CapturedResponseTransport(expected_body, response_body)
    catalog = load_time_catalog(campaign / "inputs" / dataset / "catalog")
    with httpx.Client(
        transport=transport,
        trust_env=False,
        follow_redirects=False,
        timeout=5,
    ) as client:
        provider = OpenAIProvider(
            client,
            "https://api.openai.com/v1",
            "offline-replay-only",
            2000,
        )
        context, extraction, usage = extract_time(
            provider,
            "gpt-6-luna",
            catalog,
            case["source"],
            case["sender"],
            case["text"],
            date.fromisoformat(case["received_date"]),
        )
        validation = validate_time(extraction, context, catalog)
    actual = {
        "intent": extraction.intent,
        "entries": stable_entries(validation),
        "extraction_activities": [item.model_dump() for item in extraction.activities],
        "review": bool(validation.requires_review),
        "validation_issues": list(validation.issues),
        "input_tokens": int(usage.get("input_tokens", 0)),
        "output_tokens": int(usage.get("output_tokens", 0)),
    }
    expected = {
        key: candidate[key]
        for key in (
            "intent",
            "entries",
            "extraction_activities",
            "review",
            "validation_issues",
            "input_tokens",
            "output_tokens",
        )
    }
    if actual != expected:
        raise AssertionError(
            f"Integrated replay changed evaluated output for {case['case_id']}."
        )
    return {
        "dataset": dataset,
        "case_id": case["case_id"],
        "version": "2.1",
        "request_sha256": hashlib.sha256(expected_body).hexdigest(),
        "response_sha256": hashlib.sha256(response_body).hexdigest(),
        "exact_result_match": True,
        "exact_request_match": transport.requests == 1,
    }


def main() -> int:
    """Replay all integrated candidate responses without making network calls."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    rows = []
    for dataset in ("V4", "V5", "V6"):
        cases = {
            row["case_id"]: row
            for row in (
                json.loads(line)
                for line in (args.campaign / "inputs" / dataset / "model_inputs.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
                if line.strip()
            )
        }
        result_path = args.campaign / "api" / "results" / dataset / "prompt-2.1.jsonl"
        candidates = [
            json.loads(line)
            for line in result_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        for candidate in candidates:
            rows.append(
                replay_one(
                    args.campaign, dataset, cases[candidate["case_id"]], candidate
                )
            )
    if len(rows) != 100 or not all(row["exact_result_match"] for row in rows):
        raise AssertionError("Expected 100 exact integration replays.")
    report = {
        "status": "passed",
        "network_requests": 0,
        "model_inferences": 0,
        "replayed_cases": len(rows),
        "exact_request_and_result_matches": len(rows),
        "results": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {key: value for key, value in report.items() if key != "results"}, indent=2
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
