"""Replay the review-only date candidate on the three measured direct suites."""

import argparse
import json
from pathlib import Path
from typing import Any

from app.domain import Extraction, Order, check_order
from app.excel import read_catalog, read_mapping
from app.observability import issue_codes
from app.order_task import _validate_date_result
from benchmarks.orders.case_diagnostics import (
    labels,
    load_json,
    rows,
    safe_case,
    snapshot_key,
    stage_counts,
)
from benchmarks.orders.date_candidate import fill_draft_date
from benchmarks.orders.run_local import REPO, ROOT, capture, sha, verify_fixtures

CHECKPOINT = "dbd5afaf1cb07046412eea2e158727ce92ee6d77"
EXPERIMENTS = (
    ("legacy-360", "local-full-legacy-v1.json", "local-full-legacy-cases-v1.json"),
    (
        "expanded-main-300",
        "local-full-expanded-v1.json",
        "local-full-expanded-cases-v1.json",
    ),
    ("paired-local-direct-39", "cloud-paired-candidate-v1.json", None),
)


def find_run(summary: dict) -> Path:
    matches = []
    for path in (REPO / "data" / "order-benchmark").glob("*/public-summary.json"):
        try:
            if load_json(path) == summary:
                matches.append(path.parent)
        except (OSError, ValueError):
            continue
    if len(matches) != 1:
        raise ValueError(
            "Expected exactly one private run matching the published summary"
        )
    return matches[0]


def replay_suite(
    suite: str,
    summary: dict,
    original: list[dict],
    report: Path,
    *,
    integrated: bool = False,
) -> dict[str, Any]:
    fixture = ROOT / "fixtures" / f"{suite}.v2.jsonl"
    gold = labels(suite)
    metadata = load_json(report / "metadata.json")
    if (
        metadata["dataset_sha256"] != sha(fixture)
        or metadata["prompt_version"] != summary["prompt_version"]
        or metadata["planned_cases"] != len(gold)
        or metadata["capture_synthetic_extractions"] is not True
    ):
        raise ValueError("Unexpected report metadata")
    cloud = suite == "paired-local-direct-39"
    catalog_path = (
        (report.parent if cloud else report.parents[1]) / "data" / "catalog.xlsx"
    )
    if (
        metadata["provider"] != ("openai" if cloud else "llama_cpp")
        or metadata["model"] != summary["model"]
        or metadata["catalog_sha256"] != sha(catalog_path)
        or metadata["mapping_sha256"] != sha(REPO / "config" / "mapping.json")
    ):
        raise ValueError("Unexpected model, catalog or mapping")
    private = rows(report / "cases.jsonl")
    measured = summary["metrics"] if cloud else summary["stages"][suite]
    if not len(private) == len(original) == len(gold):
        raise ValueError("Incomplete measured suite")
    if any(measured[key] != value for key, value in stage_counts(original).items()):
        raise ValueError("Published summary and cases disagree")
    catalog = (
        read_catalog(catalog_path, read_mapping(REPO / "config" / "mapping.json"))
        if integrated
        else None
    )
    after = []
    changed = []
    repaired = []
    regressed = []
    for raw, old, label in zip(private, original, gold, strict=True):
        if safe_case(raw, label) != old:
            raise ValueError("Private row does not match the published diagnostics")
        proposal = raw["proposed_order"]
        updated = (
            proposal
            if raw["error"]
            else fill_draft_date(
                proposal,
                intent=raw["actual_intent"],
                current=label["current"],
                review=raw["review"],
                issue_codes=old["issue_codes"],
                messages=label["messages"],
            )
        )
        if integrated and not raw["error"]:
            extraction = Extraction.model_validate(raw["extraction"])
            current = (
                check_order(Order.model_validate(label["current"]), catalog)
                if label["current"] is not None
                else None
            )
            source = "\n".join(message["text"] for message in label["messages"])
            draft, issues = _validate_date_result(
                extraction, current, source, catalog, messages=label["messages"]
            )
            review = bool(issues) or (
                draft is None and extraction.intent != "non_order"
            )
            codes = issue_codes(issues, len(extraction.ambiguities))
            if review and not codes:
                codes = ["missing_proposal"]
            if (
                extraction.intent != raw["actual_intent"]
                or review != raw["review"]
                or codes != old["issue_codes"]
                or snapshot_key(draft.model_dump() if draft is not None else None)
                != snapshot_key(updated)
            ):
                raise ValueError(
                    "Integrated validation differs from the measured candidate"
                )
        if updated == proposal:
            after.append(old)
            continue
        if (
            proposal is None
            or updated is None
            or not raw["review"]
            or {**updated, "delivery_date": None} != proposal
            or raw["error"]
        ):
            raise ValueError("Change outside the date-only review contract")
        order_exact = snapshot_key(updated) == snapshot_key(raw["expected_order"])
        new = safe_case(
            {
                **raw,
                "proposed_order": updated,
                "order_exact": order_exact,
                "exact": raw["intent_exact"] and order_exact,
            },
            label,
        )
        changed.append(old["case_id"])
        if new["exact"] and not old["exact"]:
            repaired.append(old["case_id"])
        if old["exact"] and not new["exact"]:
            regressed.append(old["case_id"])
        after.append(new)
    return {
        "status": "complete",
        "before": stage_counts(original),
        "after": stage_counts(after),
        "changed_case_ids": changed,
        "repaired_case_ids": repaired,
        "regressed_case_ids": regressed,
        "changed_but_nonexact_case_ids": [
            case["case_id"]
            for case in after
            if case["case_id"] in changed and not case["exact"]
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--integrated", action="store_true")
    args = parser.parse_args()
    verify_fixtures()
    changed = set(
        capture(
            [
                "git",
                "diff",
                "--name-only",
                CHECKPOINT,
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
            ]
        ).splitlines()
    )
    allowed = (
        {
            "app/order_dates.py",
            "app/order_task.py",
            "app/worker.py",
            "scripts/evaluate.py",
        }
        if args.integrated
        else set()
    )
    if changed != allowed:
        raise ValueError("Unexpected measured implementation or fixture changes")
    measured_replay = (
        load_json(ROOT / "results" / "date-draft-replay-v1.json")
        if args.integrated
        else None
    )
    result: dict[str, Any] = {
        "experiment": (
            "integrated-tomorrow-replay-v1"
            if args.integrated
            else "review-only-tomorrow-replay-v1"
        ),
        "measurement_checkpoint": CHECKPOINT,
        "replay_revision": capture(["git", "rev-parse", "HEAD"]),
        "inference_calls": 0,
        "cloud_calls": 0,
        "holdout_used": False,
        "suites": {},
    }
    for suite, summary_file, cases_file in EXPERIMENTS:
        summary = load_json(ROOT / "results" / summary_file)
        if summary["holdout_used"] is not False:
            raise ValueError("Unexpected holdout report")
        original = (
            load_json(ROOT / "results" / cases_file)["stages"][suite]
            if cases_file
            else summary["cases"]
        )
        try:
            run = find_run(summary)
            report = run / "marketing-profile" / suite if cases_file else run / suite
            result["suites"][suite] = replay_suite(
                suite, summary, original, report, integrated=args.integrated
            )
        except (OSError, ValueError, KeyError, TypeError):
            result["suites"][suite] = {"status": "missing_or_unverified_artifacts"}
    if measured_replay is not None:
        result["matches_candidate"] = result["suites"] == measured_replay["suites"]
    filename = (
        "date-integrated-replay-v1.json"
        if args.integrated
        else "date-draft-replay-v1.json"
    )
    destination = ROOT / "results" / filename
    with destination.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(destination.name)


if __name__ == "__main__":
    main()
