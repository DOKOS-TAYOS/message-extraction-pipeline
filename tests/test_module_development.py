"""Check synthetic development labels, not model accuracy or holdout."""

import json
from datetime import date
from pathlib import Path

import pytest

from app.report_task import ReportExtraction, build_report_request, validate_report
from app.time_catalog import load_time_catalog
from app.time_task import TimeExtraction, build_time_request
from app.time_validation import validate_time
from scripts.module_evaluation import score_module_case

ROOT = Path(__file__).parent
CASES = [
    json.loads(line)
    for line in (ROOT / "fixtures" / "module_development.jsonl")
    .read_text(encoding="utf-8")
    .splitlines()
]


@pytest.mark.parametrize("case", CASES, ids=[case["case_id"] for case in CASES])
def test_module_development_oracle(case: dict) -> None:
    catalog = load_time_catalog(ROOT / "fixtures" / "time_tracking")
    day = date.fromisoformat(case["received_date"])
    assert case["expected_review"] is True
    if case["module"] == "time_tracking":
        context, _ = build_time_request(
            catalog, case["source"], case["sender"], case["text"], day
        )
        validation = validate_time(
            TimeExtraction.model_validate(case["oracle"]), context, catalog
        )
        entries = [
            {
                "issue_id": draft.issue_id,
                "work_date": draft.work_date.isoformat(),
                "minutes": draft.minutes,
            }
            for draft in validation.drafts
        ]
        assert entries == case["expected_entries"]
        assert validation.requires_review
        counts = score_module_case(
            case,
            {
                "case_id": case["case_id"],
                "entries": entries,
                "review": validation.requires_review,
            },
        )
        assert counts["exact"] == 1
        assert counts["missed_required_reviews"] == 0
    else:
        context, _ = build_report_request(
            catalog,
            case["source"],
            case["sender"],
            case["expected_reference"],
            case["text"],
            day,
        )
        result = ReportExtraction.model_validate(case["oracle"])
        assert (
            bool(validate_report(context, result, catalog)) == case["expected_blocked"]
        )
        counts = score_module_case(
            case,
            {
                "case_id": case["case_id"],
                "facts": result.model_dump()["facts"],
                "reference": context.issue_id,
                "review": True,
            },
        )
        assert counts["exact"] == int(case["expected_oracle_exact"])
        if not case["expected_oracle_exact"]:
            assert counts["missing_fields"] == counts["uncovered_lines"] == 1
