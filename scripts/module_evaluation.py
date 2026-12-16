"""Offline exact-match counts for labeled time and report predictions.

Inputs are normalized, restored local records, not raw provider responses.
This module performs no inference, persistence or approval.
"""

import argparse
import json
from collections import Counter
from collections.abc import Hashable, Sequence
from pathlib import Path

TimeEntry = tuple[str, str, int]  # issue ID, ISO work date, integer minutes
TimeLiteralEntry = tuple[str, str, int, str]  # export fields plus exact evidence
ReportFact = tuple[int, str, str]  # source line, kind, exact evidence


def _matched[T: Hashable](expected: Sequence[T], actual: Sequence[T]) -> int:
    return sum((Counter(expected) & Counter(actual)).values())


def score_time_entries(
    expected: Sequence[TimeEntry], actual: Sequence[TimeEntry]
) -> dict[str, int]:
    """Count jointly correct entries; repeated entries never inflate recall."""
    matched = _matched(expected, actual)
    exact = int(matched == len(expected) == len(actual))
    return {
        "expected_entries": len(expected),
        "predicted_entries": len(actual),
        "matched_entries": matched,
        "missing_entries": len(expected) - matched,
        "unexpected_entries": len(actual) - matched,
        "exportable_fields_exact": exact,
        "exact": exact,
    }


def score_time_predictions(
    expected_exportable: Sequence[TimeEntry],
    actual_exportable: Sequence[TimeEntry],
    evidence_validity: Sequence[bool],
    expected_literal: Sequence[TimeLiteralEntry],
    actual_literal: Sequence[TimeLiteralEntry],
) -> dict[str, int]:
    """Keep export fields, source support and literal-oracle match independent."""
    if any(type(valid) is not bool for valid in evidence_validity):
        raise ValueError("Evidence validity must contain booleans.")
    export_counts = score_time_entries(expected_exportable, actual_exportable)
    literal_matched = _matched(expected_literal, actual_literal)
    valid_evidence = sum(evidence_validity)
    return {
        **export_counts,
        "evidence_checked_activities": len(evidence_validity),
        "evidence_valid_activities": valid_evidence,
        "evidence_invalid_activities": len(evidence_validity) - valid_evidence,
        "all_evidence_valid": int(valid_evidence == len(evidence_validity)),
        "oracle_literal_expected_entries": len(expected_literal),
        "oracle_literal_predicted_entries": len(actual_literal),
        "oracle_literal_matched_entries": literal_matched,
        "oracle_literal_missing_entries": len(expected_literal) - literal_matched,
        "oracle_literal_unexpected_entries": len(actual_literal) - literal_matched,
        "oracle_literal_exact": int(
            literal_matched == len(expected_literal) == len(actual_literal)
        ),
    }


def score_report_facts(
    expected: Sequence[ReportFact], actual: Sequence[ReportFact], lines: Sequence[str]
) -> dict[str, int]:
    """Count exact labeled facts and source evidence defects separately."""
    matched = _matched(expected, actual)
    supported = [
        fact
        for fact in actual
        if 1 <= fact[0] <= len(lines) and lines[fact[0] - 1] == fact[2]
    ]
    supported_lines = {fact[0] for fact in supported}
    return {
        "expected_fields": len(expected),
        "predicted_fields": len(actual),
        "matched_fields": matched,
        "missing_fields": len(expected) - matched,
        "unexpected_fields": len(actual) - matched,
        "unsupported_assertions": len(actual) - len(supported),
        "duplicate_evidence": len(supported) - len(supported_lines),
        "uncovered_lines": len(lines) - len(supported_lines),
        "missing_required_fields": int(
            not any(fact[1] == "activity" for fact in supported)
        ),
        "exact": int(matched == len(expected) == len(actual)),
    }


def _entries(rows: list[dict]) -> list[TimeEntry]:
    if not isinstance(rows, list):
        raise ValueError("Invalid normalized time entries.")
    entries = [(row["issue_id"], row["work_date"], row["minutes"]) for row in rows]
    if any(
        not isinstance(issue, str)
        or not isinstance(day, str)
        or type(minutes) is not int
        for issue, day, minutes in entries
    ):
        raise ValueError("Invalid normalized time entry.")
    return entries


def _facts(rows: list[dict]) -> list[ReportFact]:
    if not isinstance(rows, list):
        raise ValueError("Invalid normalized report facts.")
    facts = [(row["line"], row["kind"], row["evidence"]) for row in rows]
    if any(
        type(line) is not int
        or not isinstance(kind, str)
        or not isinstance(evidence, str)
        for line, kind, evidence in facts
    ):
        raise ValueError("Invalid normalized report fact.")
    return facts


def score_module_case(case: dict, prediction: dict) -> dict[str, int]:
    """Score normalized local records against independent trusted labels."""
    if case["case_id"] != prediction["case_id"]:
        raise ValueError("Mismatched case identifiers.")
    expected_review = case["expected_review"]
    review = prediction["review"]
    if type(expected_review) is not bool or type(review) is not bool:
        raise ValueError("Expected explicit review decisions.")
    if case["module"] == "time_tracking":
        counts = score_time_entries(
            _entries(case["expected_entries"]), _entries(prediction["entries"])
        )
    elif case["module"] == "work_reports":
        lines = [line for line in case["text"].splitlines() if line.strip()]
        counts = score_report_facts(
            _facts(case["expected_facts"]), _facts(prediction["facts"]), lines
        )
        if not isinstance(case["expected_reference"], str) or not isinstance(
            prediction["reference"], str
        ):
            raise ValueError("Invalid normalized report reference.")
        counts["reference_exact"] = int(
            case["expected_reference"] == prediction["reference"]
        )
        counts["exact"] *= counts["reference_exact"]
    else:
        raise ValueError("Unsupported evaluation module.")
    counts.update(
        required_review_cases=int(expected_review),
        missed_required_reviews=int(expected_review and not review),
        unsafe_without_review=int(not review and not counts["exact"]),
    )
    return counts


def _index(rows: Sequence[dict]) -> dict[str, dict]:
    indexed = {}
    for row in rows:
        key = row["case_id"]
        if not isinstance(key, str) or not key or key in indexed:
            raise ValueError("Invalid or duplicate case identifier.")
        indexed[key] = row
    return indexed


def summarize_module_predictions(
    cases: Sequence[dict], predictions: Sequence[dict]
) -> dict[str, dict[str, int]]:
    """Return per-module aggregate counts, keeping missing/error rows visible."""
    labels = _index(cases)
    observed = _index(predictions)
    if observed.keys() - labels.keys():
        raise ValueError("Unknown prediction case identifier.")
    totals: dict[str, Counter[str]] = {}
    for key, case in labels.items():
        module = case["module"]
        if module not in {"time_tracking", "work_reports"}:
            raise ValueError("Unsupported evaluation module.")
        counts = totals.setdefault(
            module, Counter(planned=0, scored=0, missing=0, errors=0)
        )
        counts["planned"] += 1
        if key not in observed:
            counts["missing"] += 1
            continue
        prediction = observed[key]
        error = prediction.get("error", False)
        if type(error) is not bool:
            raise ValueError("Expected explicit error status.")
        if error:
            counts["errors"] += 1
            continue
        counts.update(score_module_case(case, prediction))
        counts["scored"] += 1
    return {module: dict(counts) for module, counts in totals.items()}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    parser.add_argument("predictions", type=Path)
    args = parser.parse_args(argv)

    def load(path: Path) -> list[dict]:
        return [
            json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
        ]

    try:
        summary = summarize_module_predictions(
            load(args.labels), load(args.predictions)
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        parser.error("Invalid module labels or normalized predictions.")
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
