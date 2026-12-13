"""One final synthetic holdout comparison; no raw extraction capture or public rows."""

import argparse
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

from app.excel import read_catalog, read_mapping
from app.llm import prompt_version
from app.settings import Settings
from benchmarks.orders.bounded_direct import run_cases
from benchmarks.orders.run_cloud import BODY_LIMIT, RequestGuard
from benchmarks.orders.run_local import (
    BUILD,
    CATALOG_HASH,
    CLARIFICATION,
    MODEL,
    MODEL_HASH,
    REPO,
    URL,
    capture,
    port_open,
    prepare_catalog,
    profile_args,
    public_summary,
    read_json,
    running_server,
    sha,
    verify_fixtures,
    write_json,
)
from scripts.evaluate import evaluate_case, prepare_cases
from scripts.evaluation_report import summarize

FROZEN = "9177b019d8f32876f20dccb3486cf2b2664af6d7"
HOLDOUT = REPO / "data" / "generalization-holdout-75.jsonl"
HOLDOUT_SHA = "7250006dd1fca664fa54a566468d0d448f2ea80aaf9dcbb1674af6e9bdaba70c"
PRIVATE = REPO / "data" / "order-benchmark" / "final-holdout-v1"
PLANNED = 75
CLOUD_MODEL = "gpt-6-luna"
APPROVAL = "0.50"


def verify_source() -> None:
    verify_fixtures()
    if capture(["git", "status", "--porcelain"]):
        raise ValueError("Expected clean checkout")
    subprocess.run(
        [
            "git",
            "diff",
            "--quiet",
            FROZEN,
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
    subprocess.run(
        ["git", "check-ignore", "--quiet", str(HOLDOUT)], cwd=REPO, check=True
    )
    if HOLDOUT.is_symlink() or sha(HOLDOUT) != HOLDOUT_SHA:
        raise ValueError("Original frozen synthetic holdout required")


def policy_exceptions(cases: list[dict], rows: list[dict]) -> int:
    """Count exact pure line deletions with a legacy mandatory-review label."""
    count = 0
    for case, row in zip(cases[: len(rows)], rows, strict=True):
        if (
            row["error"]
            or not row["exact"]
            or row["review"]
            or not row["expected_review"]
            or row["expected_intent"] != "modify"
        ):
            continue
        current, expected = case["current"], case["expected_order"]
        if current is None or expected is None or not expected.lines:
            continue
        before = {line.sku: line for line in current.lines}
        after = {line.sku: line for line in expected.lines}
        if (
            after.keys() < before.keys()
            and all(before[sku] == line for sku, line in after.items())
            and current.delivery_date == expected.delivery_date
        ):
            count += 1
    return count


def metadata(settings: Settings) -> dict[str, Any]:
    return {
        "source_revision": capture(["git", "rev-parse", "HEAD"]),
        "frozen_revision": FROZEN,
        "dataset_sha256": HOLDOUT_SHA,
        "catalog_cells_sha256": CATALOG_HASH,
        "mapping_sha256": sha(settings.config),
        "planned_cases": PLANNED,
        "provider": settings.ai_provider,
        "model": settings.model,
        "prompt_version": prompt_version(settings),
        "holdout_used": True,
        "auto_accept": False,
        "max_output_tokens": 2000,
        "timeout_seconds": 120,
    }


def run_preflight(settings: Settings, cases: list[dict], catalog: Any) -> dict:
    guard = RequestGuard(settings.api_base, call_limit=PLANNED)

    def mock(request: httpx.Request) -> httpx.Response:
        guard.check(request)
        return httpx.Response(400, json={})

    with httpx.Client(transport=httpx.MockTransport(mock), trust_env=False) as client:
        for case in cases:
            row = evaluate_case(case, client, settings, settings.model, catalog)
            if row.get("failure_code") != "http_400":
                raise ValueError("Offline request preflight failed")
    if guard.calls != PLANNED:
        raise ValueError("Incomplete offline preflight")
    return {
        "status": "ready",
        "network_calls": 0,
        "planned_requests": guard.calls,
        "max_request_bytes": guard.max_body_bytes,
        "request_byte_limit": BODY_LIMIT,
        "estimated_reservation_usd": round(PLANNED * 0.006, 3),
        "cost_note": "Planning estimate, not a billing guarantee.",
    }


def evaluate(
    settings: Settings,
    cases: list[dict],
    catalog: Any,
    out: Path,
    client: httpx.Client,
    deadline: float,
) -> dict[str, Any]:
    rows, status = run_cases(
        cases,
        client,
        settings,
        catalog,
        out,
        capture_extraction=False,
        deadline=deadline,
    )
    result: dict[str, Any] = {"status": status, "completed_cases": len(rows)}
    if rows:
        metrics = public_summary(summarize(rows))
        exceptions = policy_exceptions(cases, rows)
        result["metrics"] = metrics
        result["exact_line_removal_review_exceptions"] = exceptions
        result["policy_missed_required_reviews"] = (
            metrics["missed_required_reviews"] - exceptions
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["local", "preflight", "cloud"])
    parser.add_argument("--approved-budget-usd", choices=[APPROVAL])
    parser.add_argument("--distribution", default="Ubuntu")
    parser.add_argument("--server")
    parser.add_argument("--gguf")
    args = parser.parse_args()
    if (args.mode == "cloud") != bool(args.approved_budget_usd):
        parser.error(
            "Cloud requires a separate explicit USD 0.50 estimated budget approval"
        )
    verify_source()
    if args.mode == "local" and (os.name != "nt" or port_open()):
        raise SystemExit("Local run requires original Windows/WSL setup and free port")
    if args.mode == "cloud":
        prior = read_json(PRIVATE / "preflight" / "public-summary.json")
        if (
            prior["status"] != "ready"
            or prior["network_calls"] != 0
            or prior["dataset_sha256"] != HOLDOUT_SHA
            or prior["frozen_revision"] != FROZEN
            or prior["planned_requests"] != PLANNED
        ):
            raise ValueError("Expected successful final offline preflight")
        env_path = Path(os.environ.get("MEP_ENV_FILE", str(REPO / ".env")))
        key = os.environ.get("OPENAI_API_KEY") or dotenv_values(
            env_path, interpolate=False
        ).get("OPENAI_API_KEY")
        if not key:
            raise SystemExit("Existing OpenAI credentials are required")
    else:
        key = "offline-preflight" if args.mode == "preflight" else ""

    # Exclusive directory is the one-shot marker. Never overwrite or resume.
    out = PRIVATE / args.mode
    out.mkdir(parents=True, exist_ok=False)
    local = args.mode == "local"
    settings = Settings(
        data=prepare_catalog(out),
        config=REPO / "config" / "mapping.json",
        demo=False,
        auto_accept=False,
        ai_provider="llama_cpp" if local else "openai",
        model=MODEL if local else CLOUD_MODEL,
        api_key=key,
        ai_base_url=URL + "/v1" if local else "",
        ai_timeout_seconds=120,
        max_output_tokens=2000,
        extra_instructions=CLARIFICATION.read_text(encoding="utf-8").strip(),
    )
    settings.validate_provider()
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    cases = prepare_cases(HOLDOUT, settings, catalog)
    if len(cases) != PLANNED:
        raise ValueError("Unexpected frozen holdout size")
    status = {**metadata(settings), "status": "blocked", "cloud_calls": 0}
    guard = None
    try:
        if local:
            wsl = ["wsl.exe", "-d", args.distribution, "--exec"]
            home = capture(
                wsl + ["python3", "-c", "from pathlib import Path; print(Path.home())"]
            )
            server = (
                args.server
                or home + "/.local/share/mwa/llama.cpp/build-mwa/bin/llama-server"
            )
            gguf = args.gguf or (
                home + "/.cache/huggingface/hub/models--ggml-org--Qwen3.5-4B-GGUF/"
                "snapshots/8d43d974efc48399cb58957ad49c8b26bf5a109c/Qwen3.5-4B-Q4_K_M.gguf"
            )
            if capture(wsl + ["sha256sum", gguf], timeout=300).split()[0] != MODEL_HASH:
                raise ValueError("GGUF hash mismatch")
            if BUILD not in capture(wsl + [server, "--version"]):
                raise ValueError("llama.cpp build mismatch")
            status.update(gguf_sha256=MODEL_HASH, llama_cpp_commit=BUILD)
            deadline = time.monotonic() + 600
            with (
                running_server(
                    wsl,
                    profile_args(server, gguf, "marketing-profile"),
                    out / "server",
                    deadline,
                ),
                httpx.Client(
                    timeout=httpx.Timeout(120, connect=10),
                    trust_env=False,
                    follow_redirects=False,
                    transport=httpx.HTTPTransport(retries=0),
                ) as client,
            ):
                status.update(evaluate(settings, cases, catalog, out, client, deadline))
        elif args.mode == "preflight":
            status.update(run_preflight(settings, cases, catalog))
        else:
            if any(
                prior[key] != status[key]
                for key in (
                    "provider",
                    "model",
                    "prompt_version",
                    "catalog_cells_sha256",
                    "mapping_sha256",
                    "max_output_tokens",
                    "timeout_seconds",
                )
            ):
                raise ValueError("Preflight configuration mismatch")
            guard = RequestGuard(settings.api_base, call_limit=PLANNED)
            with httpx.Client(
                timeout=httpx.Timeout(120, connect=10),
                trust_env=False,
                follow_redirects=False,
                transport=httpx.HTTPTransport(retries=0),
                event_hooks={"request": [guard.check]},
            ) as client:
                status.update(
                    evaluate(
                        settings, cases, catalog, out, client, time.monotonic() + 600
                    )
                )
            status["approved_estimated_budget_usd"] = APPROVAL
            metrics = status.get("metrics")
            if metrics:
                status["estimated_usage_usd"] = round(
                    (metrics["input_tokens"] * 0.10 + metrics["output_tokens"] * 0.50)
                    / 1e6,
                    6,
                )
                status["cost_note"] = (
                    "Historical-rate token estimate, not a billing receipt."
                )
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        status["status"] = "blocked"
        status["error_type"] = type(exc).__name__
        raise SystemExit("Final run blocked; preserve private artifacts") from None
    finally:
        if local:
            status["port_8080_closed"] = not port_open()
            if not status["port_8080_closed"]:
                status["status"] = "blocked: server cleanup"
        if guard is not None:
            status["cloud_calls"] = guard.calls
        write_json(out / "public-summary.json", status)
        print("Final report prepared in the ignored run directory.")


if __name__ == "__main__":
    main()
