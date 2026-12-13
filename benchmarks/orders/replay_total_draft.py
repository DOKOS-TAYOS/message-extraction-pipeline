"""Offline final-total candidate replay on the verified date-adjusted reference."""

import argparse
import json
from pathlib import Path
from typing import Any

from app.domain import Extraction, Order, check_order
from app.excel import read_catalog, read_mapping
from app.order_task import _validate_date_result, validate_result
from benchmarks.orders.case_diagnostics import (
    labels,
    load_json,
    rows,
    safe_case,
    snapshot_key,
    stage_counts,
)
from benchmarks.orders.replay_date_draft import EXPERIMENTS, find_run, replay_suite
from benchmarks.orders.run_local import REPO, ROOT, capture, verify_fixtures
from benchmarks.orders.total_candidate import repair_total

CHECKPOINT = "52dadc1767a3f4bdad081d9ca125c3fafade981c"


def diagnostic(raw: dict, label: dict, draft: Order | None) -> dict[str, Any]:
    snapshot = draft.model_dump() if draft is not None else None
    order_exact = snapshot_key(snapshot) == snapshot_key(raw["expected_order"])
    return safe_case(
        {
            **raw,
            "proposed_order": snapshot,
            "order_exact": order_exact,
            "exact": raw["intent_exact"] and order_exact,
        },
        label,
    )


def replay(
    suite: str,
    summary: dict,
    original: list[dict],
    report: Path,
    reference: dict,
    *,
    integrated: bool = False,
) -> dict[str, Any]:
    # Reuse the previously verified metadata, raw-row and production validation checks.
    if replay_suite(suite, summary, original, report, integrated=True) != reference:
        raise ValueError("Date-adjusted reference could not be reproduced")
    catalog_path = (
        (report.parent if suite == "paired-local-direct-39" else report.parents[1])
        / "data"
        / "catalog.xlsx"
    )
    catalog = read_catalog(catalog_path, read_mapping(REPO / "config" / "mapping.json"))
    before = []
    after = []
    changed = []
    repaired = []
    regressed = []
    for raw, old, label in zip(
        rows(report / "cases.jsonl"), original, labels(suite), strict=True
    ):
        if raw["error"]:
            before.append(old)
            after.append(old)
            continue
        result = Extraction.model_validate(raw["extraction"])
        current = (
            check_order(Order.model_validate(label["current"]), catalog)
            if label["current"] is not None
            else None
        )
        source = "\n".join(message["text"] for message in label["messages"])
        proposal, issues = _validate_date_result(
            result, current, source, catalog, messages=label["messages"]
        )
        updated = repair_total(result, current, source, catalog, proposal, issues)
        if integrated:
            diagnostics: dict[str, bool] = {}
            draft, integrated_issues = validate_result(
                result,
                current,
                source,
                catalog,
                messages=label["messages"],
                diagnostics=diagnostics,
            )
            if (
                draft != updated
                or integrated_issues != issues
                or diagnostics != {"explicit_total_corrected": updated != proposal}
            ):
                raise ValueError(
                    "Integrated validation differs from the total candidate"
                )
            updated = draft

        previous = diagnostic(raw, label, proposal)
        candidate = diagnostic(raw, label, updated)
        before.append(previous)
        after.append(candidate)
        if updated != proposal:
            if not old["review"]:
                raise ValueError("Unexpected change to unreviewed draft")
            changed.append(old["case_id"])
            if candidate["exact"] and not previous["exact"]:
                repaired.append(old["case_id"])
            if previous["exact"] and not candidate["exact"]:
                regressed.append(old["case_id"])
    if stage_counts(before) != reference["after"]:
        raise ValueError("Unexpected reference counts")
    return {
        "status": "complete",
        "before": stage_counts(before),
        "after": stage_counts(after),
        "changed_case_ids": changed,
        "repaired_case_ids": repaired,
        "regressed_case_ids": regressed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--integrated", action="store_true")
    args = parser.parse_args()
    verify_fixtures()
    if capture(["git", "status", "--porcelain"]):
        raise ValueError("Expected clean checkout")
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
            "app/order_task.py",
            "app/order_totals.py",
            "app/worker.py",
        }
        if args.integrated
        else set()
    )
    if changed != allowed:
        raise ValueError("Unexpected implementation change")
    measured = (
        load_json(ROOT / "results" / "total-draft-replay-v1.json")
        if args.integrated
        else None
    )
    reference = load_json(ROOT / "results" / "date-integrated-replay-v1.json")
    if reference["matches_candidate"] is not True:
        raise ValueError("Expected verified date reference")
    output: dict[str, Any] = {
        "experiment": (
            "integrated-final-total-v1"
            if args.integrated
            else "review-only-final-total-v1"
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
            output["suites"][suite] = replay(
                suite,
                summary,
                original,
                report,
                reference["suites"][suite],
                integrated=args.integrated,
            )
        except (OSError, ValueError, KeyError, TypeError):
            output["suites"][suite] = {"status": "missing_or_unverified_artifacts"}
    if measured is not None:
        output["matches_candidate"] = output["suites"] == measured["suites"] and all(
            s["status"] == "complete" for s in output["suites"].values()
        )
    filename = (
        "total-integrated-replay-v1.json"
        if args.integrated
        else "total-draft-replay-v1.json"
    )
    destination = ROOT / "results" / filename
    with destination.open("x", encoding="utf-8") as stream:
        json.dump(output, stream, indent=2)
        stream.write("\n")
    print(destination.name)


if __name__ == "__main__":
    main()
