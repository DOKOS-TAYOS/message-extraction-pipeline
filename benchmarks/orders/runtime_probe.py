"""Reproduce the observed timeout region with the frozen local model only."""

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

import httpx

from app.excel import read_catalog, read_mapping
from app.llm import prompt_version
from app.settings import Settings
from benchmarks.orders.case_diagnostics import labels, safe_case, stage_counts
from benchmarks.orders.run_local import (
    CLARIFICATION,
    MODEL,
    REPO,
    ROOT,
    URL,
    verify_fixtures,
)
from scripts.evaluate import evaluate_case, prepare_cases

SELECTION = {
    "expanded-main-300": tuple(f"expanded-{i:03d}" for i in range(297, 301)),
    "legacy-360": tuple(f"synthetic-{i:03d}" for i in range(1, 21)),
}
WSL_HEALTH = """
import json, sys, urllib.request
try:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open("http://127.0.0.1:8080/v1/models", timeout=3) as response:
        sys.exit(0 if any(m["id"] == "qwen3.5-4b" for m in json.load(response)["data"]) else 1)
except Exception:
    sys.exit(1)
"""


def health(distribution: str) -> dict[str, str]:
    try:
        with httpx.Client(timeout=3, trust_env=False, follow_redirects=False) as client:
            response = client.get(URL + "/v1/models")
            response.raise_for_status()
            windows = (
                "ok"
                if any(m["id"] == MODEL for m in response.json()["data"])
                else "unexpected_model"
            )
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        windows = "unavailable"
    try:
        result = subprocess.run(
            ["wsl.exe", "-d", distribution, "--exec", "python3", "-c", WSL_HEALTH],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
            check=False,
        )
        wsl = "ok" if result.returncode == 0 else "unavailable"
    except (OSError, subprocess.TimeoutExpired):
        wsl = "unavailable"
    return {"windows": windows, "wsl": wsl}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--distribution", required=True)
    args = parser.parse_args()
    report = args.report.resolve()
    private_root = (REPO / "data" / "order-benchmark").resolve()
    settings = Settings.from_env()
    if (
        not report.is_relative_to(private_root)
        or report.parent.name != "marketing-profile"
        or report.name != "runtime-probe"
        or settings.data.resolve() != (report.parent.parent / "data").resolve()
        or settings.config.resolve() != (REPO / "config" / "mapping.json").resolve()
        or settings.ai_provider != "llama_cpp"
        or settings.ai_base_url != URL + "/v1"
        or settings.model != MODEL
        or settings.api_key
        or settings.ai_api_key
        or settings.fallback
        or settings.demo
        or settings.auto_accept
        or settings.max_output_tokens != 2000
        or settings.ai_timeout_seconds != 120
        or settings.extra_instructions
        != CLARIFICATION.read_text(encoding="utf-8").strip()
    ):
        raise ValueError("Unexpected synthetic probe configuration")
    verify_fixtures()
    settings.validate_provider()
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    report.mkdir()
    rows: list[dict[str, Any]] = []
    start_health = health(args.distribution)
    status = "complete"
    errors = 0
    if any(value != "ok" for value in start_health.values()):
        status = "blocked: initial health"
    with (report / "cases.jsonl").open("x", encoding="utf-8") as stream:
        for suite, selected in SELECTION.items():
            if status != "complete":
                break
            fixture = ROOT / "fixtures" / f"{suite}.v2.jsonl"
            gold = {case["case_id"]: case for case in labels(suite)}
            cases = {
                case["case_id"]: case
                for case in prepare_cases(fixture, settings, catalog)
            }
            if not set(selected) <= cases.keys():
                raise ValueError("Missing selected probe cases")
            with httpx.Client(
                timeout=httpx.Timeout(120, connect=10),
                trust_env=False,
                follow_redirects=False,
            ) as client:
                for case_id in selected:
                    raw = evaluate_case(
                        cases[case_id],
                        client,
                        settings,
                        MODEL,
                        catalog,
                        capture_extraction=True,
                    )
                    stream.write(json.dumps(raw, ensure_ascii=False) + "\n")
                    stream.flush()
                    safe = safe_case(raw, gold[case_id])
                    safe["seconds"] = raw["seconds"]
                    if safe["error"]:
                        errors += 1
                        safe["health_after_error"] = health(args.distribution)
                    rows.append(safe)
                    if safe["error"] and any(
                        value != "ok" for value in safe["health_after_error"].values()
                    ):
                        status = "stopped: endpoint unavailable"
                        break
                    if errors >= 2:
                        status = "stopped: two inference errors"
                        break
    output = {
        "status": status,
        "prompt_version": prompt_version(settings),
        "planned": sum(map(len, SELECTION.values())),
        "counts": stage_counts(rows),
        "start_health": start_health,
        "end_health": health(args.distribution),
        "cases": rows,
    }
    with (report / "summary.json").open("x", encoding="utf-8") as stream:
        json.dump(output, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
