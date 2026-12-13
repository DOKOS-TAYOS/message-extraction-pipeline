"""Export only fixed identifiers and derived diagnostics from frozen synthetic runs."""

from __future__ import annotations

import argparse
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
INTENTS = {"new", "modify", "cancel", "non_order", "ambiguous"}
SKUS = {f"P{i:03d}" for i in range(1, 45)}
ISSUE_CODES = {
    "suspicious_instruction",
    "quantity_limit",
    "quantity_change",
    "quantity_factor",
    "intent_evidence",
    "operation_evidence",
    "contextual_product",
    "approximate_product",
    "unknown_product",
    "duplicate_evidence",
    "quantity_evidence",
    "incompatible_unit",
    "invalid_quantity",
    "date_evidence",
    "invalid_date",
    "invalid_order",
    "cancellation",
    "empty_order",
    "ambiguous_intent",
    "inconsistent_intent",
    "missing_open_order",
    "existing_open_order",
    "missing_operations",
    "invalid_operation",
    "model_ambiguity",
    "other_validation",
    "missing_proposal",
    "processing_error",
    "prior_worker_failure",
    "delivery_date_mention",
    "operation_semantics",
}
DIRECT = ("paired-local-legacy-16", "paired-local-expanded-23")
FLAGS = ("intent_exact", "order_exact", "exact", "review")
ACTIONS = {"add", "set", "subtract", "remove"}
PHASES = {
    "claimed",
    "batch_prepared",
    "masked",
    "model_started",
    "model_returned",
    "schema_checked",
    "locally_processed",
    "extracted",
    "validation_started",
    "validation_finished",
    "stored",
    "model_skipped",
}
FAILURE_CODES = {
    "output_limit",
    "response_refused",
    "response_incomplete",
    "response_json_invalid",
    "schema_invalid",
    "timeout",
    "network",
    "database_error",
    "processing_error",
}


def safe_extraction_trace(row: dict[str, Any]) -> dict[str, Any]:
    """Derive a public shape, never copy extraction text or numeric values."""
    extraction = row.get("extraction")
    phase = row.get("last_phase")
    code = row.get("failure_code")
    if not isinstance(code, str) or not (
        code in FAILURE_CODES or re.fullmatch(r"http_[1-5][0-9]{2}", code)
    ):
        code = "processing_error" if row["error"] else None
    return {
        "last_phase": phase if isinstance(phase, str) and phase in PHASES else None,
        "failure_code": code,
        "operation_actions": [
            op["action"]
            if isinstance(op.get("action"), str) and op["action"] in ACTIONS
            else "unknown"
            for op in extraction["operations"]
        ]
        if extraction is not None
        else None,
        "extracted_date_present": extraction["delivery_date"] is not None
        if extraction is not None
        else None,
        "model_ambiguities": len(extraction["ambiguities"])
        if extraction is not None
        else None,
    }


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def rows(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def labels(stage: str) -> list[dict[str, Any]]:
    if stage != "worker":
        return rows(ROOT / "fixtures" / f"{stage}.v2.jsonl")
    return [
        {
            "case_id": f"{sequence['sequence_id']}-turn-{index}",
            "expected_intent": turn["intent"],
            "expected_review": turn.get("expected_review", False),
            "expected_order": turn["order"],
        }
        for sequence in rows(ROOT / "fixtures" / "paired-local-worker-3.jsonl")
        for index, turn in enumerate(sequence["turns"], 1)
    ]


def snapshot_key(order: dict[str, Any] | None) -> tuple | None:
    if order is None:
        return None
    return (
        order["delivery_date"],
        tuple(
            sorted(
                (line["sku"], Decimal(line["quantity"]), line["unit"])
                for line in order["lines"]
            )
        ),
    )


def safe_case(row: dict[str, Any], label: dict[str, Any]) -> dict[str, Any]:
    """Never copy raw model text, quantities, units, dates, messages or errors."""
    if (
        row["case_id"] != label["case_id"]
        or row["expected_intent"] != label["expected_intent"]
        or row["expected_review"] is not label.get("expected_review", False)
        or snapshot_key(row["expected_order"]) != snapshot_key(label["expected_order"])
        or any(type(row[key]) is not bool for key in FLAGS)
        or row["exact"] != (row["intent_exact"] and row["order_exact"])
    ):
        raise ValueError("Report does not match frozen labels or flag contract")
    actual = row["actual_intent"]
    expected = row["expected_order"]
    proposed = row["proposed_order"]
    expected_lines = {line["sku"]: line for line in (expected or {}).get("lines", [])}
    proposed_lines = {line["sku"]: line for line in (proposed or {}).get("lines", [])}
    common = expected_lines.keys() & proposed_lines.keys() & SKUS
    return {
        "case_id": label["case_id"],
        "expected_intent": label["expected_intent"],
        "actual_intent": actual
        if isinstance(actual, str) and actual in INTENTS
        else None,
        "expected_review": label.get("expected_review", False),
        **{key: row[key] for key in FLAGS},
        "error": bool(row["error"]),
        "issue_codes": sorted(
            {
                code
                if isinstance(code, str) and code in ISSUE_CODES
                else "other_validation"
                for code in row["issue_codes"]
            }
        ),
        "missing_skus": sorted((expected_lines.keys() - proposed_lines.keys()) & SKUS),
        "extra_skus": sorted((proposed_lines.keys() - expected_lines.keys()) & SKUS),
        "unknown_proposed_sku_count": len(proposed_lines.keys() - SKUS),
        "quantity_mismatch_skus": sorted(
            sku
            for sku in common
            if Decimal(expected_lines[sku]["quantity"])
            != Decimal(proposed_lines[sku]["quantity"])
        ),
        "unit_mismatch_skus": sorted(
            sku
            for sku in common
            if expected_lines[sku]["unit"] != proposed_lines[sku]["unit"]
        ),
        "proposal_is_null": proposed is None,
        "delivery_date_match": (expected or {}).get("delivery_date")
        == (proposed or {}).get("delivery_date"),
        **({"trace": safe_extraction_trace(row)} if "extraction" in row else {}),
    }


def stage_counts(cases: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "cases": len(cases),
        "errors": sum(row["error"] for row in cases),
        **{key: sum(row[key] for row in cases) for key in FLAGS},
        "required_review_cases": sum(row["expected_review"] for row in cases),
        "missed_required_reviews": sum(
            row["expected_review"] and not row["review"] for row in cases
        ),
        "unsafe_without_review": sum(
            not row["exact"] and not row["review"] for row in cases
        ),
        "correct_with_review": sum(row["exact"] and row["review"] for row in cases),
    }


def export_stage(
    run_dir: Path, summary: dict[str, Any], stage: str
) -> list[dict[str, Any]]:
    expected = labels(stage)
    actual = rows(run_dir / "marketing-profile" / stage / "cases.jsonl")
    if len(actual) != len(expected):
        raise ValueError("Incomplete or unexpected case set")
    clean = [safe_case(row, label) for row, label in zip(actual, expected, strict=True)]
    if any(
        summary["stages"][stage][key] != value
        for key, value in stage_counts(clean).items()
    ):
        raise ValueError("Case diagnostics disagree with recorded aggregate")
    return clean


def find_baseline() -> Path:
    published = load_json(ROOT / "results" / "local-diagnostic-v2.json")
    matches = [
        path.parent
        for path in (REPO / "data" / "order-benchmark").glob("*/public-summary.json")
        if load_json(path) == published
    ]
    if len(matches) != 1:
        raise ValueError(
            "Expected one private run matching the published baseline; use --run-dir"
        )
    return matches[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--baseline", action="store_true")
    group.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    run_dir = find_baseline() if args.baseline else args.run_dir.resolve()
    summary = load_json(run_dir / "public-summary.json")
    if (
        summary["status"] != "completed paired diagnostic"
        or summary["cloud_calls"] != 0
        or summary["holdout_used"] is not False
    ):
        raise ValueError("Only completed text-only local diagnostics are exportable")
    experiment = summary.get("experiment")
    candidate = experiment in {
        "unit-alias-candidate",
        "review-guard-candidate",
        "observability-candidate",
        "clarification-candidate",
    }
    full = experiment in {"full-direct-candidate", "ambiguity-candidate-v1"}
    if (
        not candidate
        and not full
        and summary != load_json(ROOT / "results" / "local-diagnostic-v2.json")
    ):
        raise ValueError(
            "Run is neither the recorded baseline nor a recognized candidate"
        )
    if full:
        suite = summary.get("suite")
        allowed_suites = (
            {"paired-local-direct-39"}
            if experiment == "ambiguity-candidate-v1"
            else {"legacy-360", "expanded-main-300"}
        )
        if suite not in allowed_suites or set(summary["stages"]) != {
            "marketing-smoke",
            suite,
        }:
            raise ValueError("Unexpected full-suite stage set")
        stages = (suite,)
    else:
        stages = (*DIRECT, "worker", *(("unit-alias-focus-9",) if candidate else ()))
    output = {
        "experiment": experiment if candidate or full else "baseline-v2",
        "stages": {stage: export_stage(run_dir, summary, stage) for stage in stages},
    }
    destination = run_dir / "public-cases.json"
    with destination.open("x", encoding="utf-8") as stream:
        json.dump(output, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(destination)


if __name__ == "__main__":
    main()
