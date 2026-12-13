"""Run frozen direct suites with a bounded failure policy, retaining private rows."""

import argparse
import json
from pathlib import Path
from typing import Any

import httpx

from app.excel import read_catalog, read_mapping
from app.llm import prompt_version
from app.settings import Settings
from benchmarks.orders.run_local import (
    CLARIFICATION,
    FULL_SUITES,
    MODEL,
    REPO,
    ROOT,
    URL,
    sha,
    verify_fixtures,
    write_json,
)
from scripts.evaluate import evaluate_case, prepare_cases, validate_capture
from scripts.evaluation_report import summarize

CLOUD_SUITE = "paired-local-direct-39"


def run_cases(
    cases: list[dict],
    client: httpx.Client,
    settings: Settings,
    catalog: Any,
    report: Path,
) -> tuple[list[dict], str]:
    rows: list[dict] = []
    consecutive = 0
    status = "complete"
    with (report / "cases.jsonl").open("x", encoding="utf-8") as stream:
        for case in cases:
            row = evaluate_case(
                case, client, settings, settings.model, catalog,
                capture_extraction=True,
            )
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush()
            rows.append(row)
            consecutive = consecutive + 1 if row["error"] else 0
            if consecutive >= 2 and len(rows) < len(cases):
                status = "stopped: consecutive errors"
                break
    return rows, status


def evaluate(
    suite: str, report: Path, settings: Settings, client: httpx.Client,
) -> dict[str, Any]:
    verify_fixtures()
    if (
        suite not in (*FULL_SUITES, CLOUD_SUITE)
        or not report.resolve().is_relative_to((REPO / "data" / "order-benchmark").resolve())
        or not settings.data.resolve().is_relative_to((REPO / "data" / "order-benchmark").resolve())
        or settings.config.resolve() != (REPO / "config" / "mapping.json").resolve()
        or settings.fallback or settings.auto_accept or settings.demo
        or settings.extra_instructions != CLARIFICATION.read_text(encoding="utf-8").strip()
        or settings.max_output_tokens != 2000
        or settings.ai_timeout_seconds != 120
    ):
        raise ValueError("Unexpected frozen benchmark configuration")
    if suite == CLOUD_SUITE:
        if settings.ai_provider != "openai" or settings.model != "gpt-6-luna":
            raise ValueError("Unexpected Cloud provider")
    elif (
        settings.ai_provider != "llama_cpp" or settings.model != MODEL
        or settings.ai_base_url != URL + "/v1"
    ):
        raise ValueError("Unexpected local provider")
    settings.validate_provider()
    fixture = ROOT / "fixtures" / f"{suite}.v2.jsonl"
    if suite != CLOUD_SUITE:
        validate_capture(fixture, report, settings)
    catalog_path = settings.data / "catalog.xlsx"
    catalog = read_catalog(catalog_path, read_mapping(settings.config))
    cases = prepare_cases(fixture, settings, catalog)
    if not cases:
        raise ValueError("Empty suite")
    metadata = {
        "provider": settings.ai_provider,
        "model": settings.model,
        "prompt_version": prompt_version(settings),
        "dataset_sha256": sha(fixture),
        "catalog_sha256": sha(catalog_path),
        "mapping_sha256": sha(settings.config),
        "planned_cases": len(cases),
        "capture_synthetic_extractions": True,
    }
    report.mkdir(parents=True)
    write_json(report / "metadata.json", metadata)
    rows, status = run_cases(cases, client, settings, catalog, report)
    summary = {**metadata, **summarize(rows), "evaluation_status": status}
    write_json(report / "summary.json", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=FULL_SUITES)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    settings = Settings.from_env()
    with httpx.Client(
        timeout=httpx.Timeout(120, connect=10), trust_env=False,
        follow_redirects=False,
    ) as client:
        evaluate(args.suite, args.report, settings, client)


if __name__ == "__main__":
    main()
