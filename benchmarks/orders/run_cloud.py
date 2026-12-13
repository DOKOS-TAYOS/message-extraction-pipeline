"""One frozen 39-case GPT-6 Luna comparison. Default mode is network-free."""

import argparse
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

from app.excel import read_catalog, read_mapping
from app.llm import prompt_version
from app.settings import Settings
from benchmarks.orders.bounded_direct import CLOUD_SUITE, evaluate
from benchmarks.orders.case_diagnostics import labels, rows, safe_case, stage_counts
from benchmarks.orders.run_local import (
    AMBIGUITY,
    CLARIFICATION,
    DIRECTION_REVISION,
    REPO,
    ROOT,
    capture,
    prepare_catalog,
    public_summary,
    verify_ambiguity_source,
    verify_fixtures,
    write_json,
)
from scripts.evaluate import evaluate_case, prepare_cases

MODEL = "gpt-6-luna"
CALL_LIMIT = 39
BODY_LIMIT = 32768
OUTPUT_LIMIT = 2000
APPROVAL_USD = "0.25"
# Estimated reservation: 32768 bytes + 4096 token overhead at $0.125/M
# (cache-write rate), plus 2000 output tokens at $0.50/M, rounded up.
# This is a conservative planning estimate, not a provider billing guarantee.
RESERVATION_USD = 0.006


class RequestGuard:
    def __init__(self, base: str, *, call_limit: int = CALL_LIMIT) -> None:
        self.base = base
        self.call_limit = call_limit
        self.calls = 0
        self.max_body_bytes = 0

    def check(self, request: httpx.Request) -> None:
        if request.method != "POST" or str(request.url) != self.base + "/responses":
            raise ValueError("Unexpected Cloud endpoint")
        body = json.loads(request.content)
        if (
            self.calls >= self.call_limit
            or len(request.content) > BODY_LIMIT
            or set(body)
            != {"model", "store", "instructions", "input", "max_output_tokens", "text"}
            or body["model"] != MODEL
            or body["store"] is not False
            or body["max_output_tokens"] != OUTPUT_LIMIT
            or body["text"]["format"]["strict"] is not True
        ):
            raise ValueError("Cloud request outside the frozen limit")
        self.calls += 1
        self.max_body_bytes = max(self.max_body_bytes, len(request.content))


def offline_preflight(settings: Settings) -> dict[str, Any]:
    guard = RequestGuard(settings.api_base)
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    cases = prepare_cases(
        ROOT / "fixtures" / f"{CLOUD_SUITE}.v2.jsonl", settings, catalog
    )
    if len(cases) != CALL_LIMIT:
        raise ValueError("Unexpected paired fixture size")

    def mock(request: httpx.Request) -> httpx.Response:
        guard.check(request)
        return httpx.Response(400, json={})

    with httpx.Client(transport=httpx.MockTransport(mock), trust_env=False) as client:
        for case in cases:
            row = evaluate_case(case, client, settings, MODEL, catalog)
            if row.get("failure_code") != "http_400":
                raise ValueError("Offline request preflight failed")
    if guard.calls != CALL_LIMIT:
        raise ValueError("Offline preflight did not exercise every request")
    return {
        "status": "ready",
        "model": MODEL,
        "prompt_version": prompt_version(settings),
        "planned_calls": guard.calls,
        "max_request_bytes": guard.max_body_bytes,
        "request_byte_limit": BODY_LIMIT,
        "max_output_tokens": OUTPUT_LIMIT,
        "estimated_reservation_usd": round(CALL_LIMIT * RESERVATION_USD, 3),
        "network_calls": 0,
        "holdout_used": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-budget-usd", choices=[APPROVAL_USD])
    parser.add_argument("--ambiguity-candidate", action="store_true")
    args = parser.parse_args()
    verify_fixtures()
    if capture(["git", "status", "--porcelain"]):
        raise SystemExit("Expected a clean checkout before the run.")
    if args.ambiguity_candidate:
        verify_ambiguity_source()
        instructions = AMBIGUITY
    else:
        subprocess.run(
            [
                "git",
                "diff",
                "--quiet",
                DIRECTION_REVISION,
                "HEAD",
                "--",
                "app",
                "scripts",
                "config",
                "requirements.txt",
                "requirements-dev.txt",
                "constraints.txt",
                "pyproject.toml",
                "benchmarks/orders/fixtures",
                "benchmarks/orders/dataset-hashes.json",
                "benchmarks/orders/action-clarification-v1.txt",
            ],
            cwd=REPO,
            check=True,
        )
        instructions = CLARIFICATION
    out = (
        REPO
        / "data"
        / "order-benchmark"
        / ("cloud-paired-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    )
    out.mkdir(parents=True)
    data = prepare_catalog(out)
    # No credentials are loaded in default offline mode.
    settings = Settings(
        data=data,
        config=REPO / "config" / "mapping.json",
        demo=False,
        auto_accept=False,
        ai_provider="openai",
        model=MODEL,
        api_key="offline-preflight",
        ai_timeout_seconds=120,
        max_output_tokens=OUTPUT_LIMIT,
        extra_instructions=instructions.read_text(encoding="utf-8").strip(),
    )
    preflight = offline_preflight(settings)
    preflight["source_revision"] = capture(["git", "rev-parse", "HEAD"])
    if not args.approved_budget_usd:
        filename = (
            "cloud-ambiguity-preflight-v1.json"
            if args.ambiguity_candidate
            else "cloud-paired-preflight-v1.json"
        )
        destination = ROOT / "results" / filename
        with destination.open("x", encoding="utf-8") as stream:
            json.dump(preflight, stream, indent=2)
            stream.write("\n")
        print(destination.name)
        return

    # Only the existing local OpenAI key is loaded, never logged or exported.
    from dataclasses import replace

    env_path = Path(os.environ.get("MEP_ENV_FILE", str(REPO / ".env")))
    key = os.environ.get("OPENAI_API_KEY") or dotenv_values(
        env_path, interpolate=False
    ).get("OPENAI_API_KEY")
    if not key:
        raise SystemExit("Existing OpenAI credentials are required.")
    settings = replace(settings, api_key=key)
    settings.validate_provider()
    guard = RequestGuard(settings.api_base)
    report = out / CLOUD_SUITE
    with httpx.Client(
        timeout=httpx.Timeout(120, connect=10),
        transport=httpx.HTTPTransport(retries=0),
        event_hooks={"request": [guard.check]},
        trust_env=False,
        follow_redirects=False,
    ) as client:
        summary = evaluate(
            CLOUD_SUITE,
            report,
            settings,
            client,
            ambiguity_candidate=args.ambiguity_candidate,
        )
    private = rows(report / "cases.jsonl")
    gold = labels(CLOUD_SUITE)
    if len(private) > len(gold):
        raise ValueError("Unexpected number of rows")
    cases = [
        safe_case(row, label)
        for row, label in zip(private, gold[: len(private)], strict=True)
    ]
    counts = stage_counts(cases)
    if any(summary[key] != value for key, value in counts.items()):
        raise ValueError("Aggregate mismatch")
    output = {
        "experiment": (
            "cloud-ambiguity-candidate-v1"
            if args.ambiguity_candidate
            else "cloud-paired-candidate-v1"
        ),
        "source_revision": preflight["source_revision"],
        "provider": "openai",
        "model": MODEL,
        "prompt_version": summary["prompt_version"],
        "dataset_sha256": summary["dataset_sha256"],
        "catalog_sha256": summary["catalog_sha256"],
        "status": summary["evaluation_status"],
        "planned_cases": CALL_LIMIT,
        "attempted_requests": guard.calls,
        "approved_estimated_budget_usd": APPROVAL_USD,
        "estimated_usage_usd": round(
            (summary["input_tokens"] * 0.10 + summary["output_tokens"] * 0.50) / 1e6, 6
        ),
        "cost_note": "Standard uncached estimate for recorded usage; failed requests and billing adjustments may not be reflected.",
        "holdout_used": False,
        "metrics": public_summary(summary),
        "cases": cases,
    }
    write_json(out / "public-summary.json", output)
    print("Private run directory:", out)


if __name__ == "__main__":
    main()
