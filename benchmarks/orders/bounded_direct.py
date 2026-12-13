"""Run frozen direct suites with a bounded failure policy, retaining private rows."""

import argparse
import json
import time
from pathlib import Path
from typing import Any

import httpx

from app.excel import read_catalog, read_mapping
from app.llm import prompt_version
from app.settings import Settings
from benchmarks.orders.run_local import (
    AMBIGUITY,
    CLARIFICATION,
    FULL_SUITES,
    MODEL,
    PAIRED_SUITE,
    REPO,
    ROOT,
    URL,
    sha,
    verify_ambiguity_source,
    verify_fixtures,
    write_json,
)
from scripts.evaluate import evaluate_case, prepare_cases, validate_capture
from scripts.evaluation_report import summarize

CLOUD_SUITE = PAIRED_SUITE


def run_cases(
    cases: list[dict],
    client: httpx.Client,
    settings: Settings,
    catalog: Any,
    report: Path,
    *,
    capture_extraction: bool = True,
    deadline: float | None = None,
) -> tuple[list[dict], str]:
    rows: list[dict] = []
    consecutive = 0
    status = "complete"
    with (report / "cases.jsonl").open("x", encoding="utf-8") as stream:
        for case in cases:
            if deadline is not None and time.monotonic() >= deadline:
                status = "stopped: deadline"
                break
            row = evaluate_case(
                case,
                client,
                settings,
                settings.model,
                catalog,
                capture_extraction=capture_extraction,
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
    suite: str,
    report: Path,
    settings: Settings,
    client: httpx.Client,
    *,
    ambiguity_candidate: bool = False,
) -> dict[str, Any]:
    verify_fixtures()
    if ambiguity_candidate:
        verify_ambiguity_source()
        if suite != PAIRED_SUITE:
            raise ValueError("Unexpected ambiguity candidate suite")
    instructions = AMBIGUITY if ambiguity_candidate else CLARIFICATION
    if (
        suite not in (*FULL_SUITES, CLOUD_SUITE)
        or not report.resolve().is_relative_to(
            (REPO / "data" / "order-benchmark").resolve()
        )
        or not settings.data.resolve().is_relative_to(
            (REPO / "data" / "order-benchmark").resolve()
        )
        or settings.config.resolve() != (REPO / "config" / "mapping.json").resolve()
        or settings.fallback
        or settings.auto_accept
        or settings.demo
        or settings.extra_instructions
        != instructions.read_text(encoding="utf-8").strip()
        or settings.max_output_tokens != 2000
        or settings.ai_timeout_seconds != 120
    ):
        raise ValueError("Unexpected frozen benchmark configuration")
    if settings.ai_provider == "openai":
        if suite != CLOUD_SUITE or settings.model != "gpt-6-luna":
            raise ValueError("Unexpected Cloud provider")
    elif (
        settings.ai_provider != "llama_cpp"
        or settings.model != MODEL
        or settings.ai_base_url != URL + "/v1"
        or (suite == PAIRED_SUITE and not ambiguity_candidate)
    ):
        raise ValueError("Unexpected local provider")
    settings.validate_provider()
    fixture = ROOT / "fixtures" / f"{suite}.v2.jsonl"
    if settings.ai_provider == "llama_cpp":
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
    parser.add_argument("suite", choices=(*FULL_SUITES, PAIRED_SUITE))
    parser.add_argument("report", type=Path)
    parser.add_argument("--ambiguity-candidate", action="store_true")
    args = parser.parse_args()
    if (args.suite == PAIRED_SUITE) != args.ambiguity_candidate:
        parser.error("The paired local suite requires the explicit ambiguity candidate")
    settings = Settings.from_env()
    if settings.ai_provider != "llama_cpp":
        parser.error("The direct CLI is local-only")
    with httpx.Client(
        timeout=httpx.Timeout(120, connect=10),
        trust_env=False,
        follow_redirects=False,
    ) as client:
        evaluate(
            args.suite,
            args.report,
            settings,
            client,
            ambiguity_candidate=args.ambiguity_candidate,
        )


if __name__ == "__main__":
    main()
