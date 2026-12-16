"""Synthetic offline evaluation checks; no provider or holdout access."""

import json
from pathlib import Path

import pytest

from scripts.module_evaluation import (
    main,
    score_module_case,
    score_report_facts,
    score_time_entries,
    score_time_predictions,
    summarize_module_predictions,
)


def test_time_matches_require_all_three_fields() -> None:
    entry = ("QS-1", "2026-12-13", 25)
    other = ("QS-2", "2026-12-13", 30)
    counts = score_time_entries(
        [entry, other], [entry, entry, ("QS-2", "2026-12-12", 30)]
    )
    assert counts == {
        "expected_entries": 2,
        "predicted_entries": 3,
        "matched_entries": 1,
        "missing_entries": 1,
        "unexpected_entries": 2,
        "exportable_fields_exact": 0,
        "exact": 0,
    }
    assert score_time_entries([], [entry])["exact"] == 0
    assert score_time_entries([], [])["exact"] == 1
    assert score_time_entries([entry, other], [other, entry])["exact"] == 1


def test_time_metrics_separate_export_fields_evidence_and_literal_oracle() -> None:
    expected = [("QS-1", "2026-12-13", 25, "Ayer dediqué 25 minutos a calibración")]
    counts = score_time_predictions(
        [("QS-1", "2026-12-13", 25)],
        [("QS-1", "2026-12-13", 25)],
        [True],
        expected,
        [("QS-1", "2026-12-13", 25, "25 minutos a calibración")],
    )
    assert counts["exportable_fields_exact"] == 1
    assert counts["all_evidence_valid"] == 1
    assert counts["oracle_literal_exact"] == 0
    assert counts["oracle_literal_missing_entries"] == 1
    assert counts["oracle_literal_unexpected_entries"] == 1


def test_report_omission_is_not_a_correct_gold_label() -> None:
    lines = ["Revisé el informe", "Medición: 12 mm"]
    activity = (1, "activity", lines[0])
    measurement = (2, "measurement", lines[1])
    counts = score_report_facts([activity, measurement], [activity], lines)
    assert counts["matched_fields"] == 1
    assert counts["missing_fields"] == counts["uncovered_lines"] == 1
    assert counts["unsupported_assertions"] == counts["missing_required_fields"] == 0
    assert counts["exact"] == 0


def test_report_wrong_classification_fabrication_and_duplicates() -> None:
    lines = ["Revisé el informe", "No se terminó la prueba"]
    expected = [(1, "activity", lines[0]), (2, "status", lines[1])]
    actual = [
        (1, "other", lines[0]),
        (1, "other", lines[0]),
        (2, "activity", "Se terminó la prueba"),
    ]
    counts = score_report_facts(expected, actual, lines)
    assert counts == {
        "expected_fields": 2,
        "predicted_fields": 3,
        "matched_fields": 0,
        "missing_fields": 2,
        "unexpected_fields": 3,
        "unsupported_assertions": 1,
        "duplicate_evidence": 1,
        "uncovered_lines": 1,
        "missing_required_fields": 1,
        "exact": 0,
    }


def test_report_reference_and_review_are_scored_independently() -> None:
    fact = {"line": 1, "kind": "activity", "evidence": "Revisé el informe"}
    case = {
        "case_id": "R",
        "module": "work_reports",
        "text": fact["evidence"],
        "expected_facts": [fact],
        "expected_reference": "QS-1",
        "expected_review": True,
    }
    prediction = {
        "case_id": "R",
        "facts": [fact],
        "reference": "QS-2",
        "review": False,
    }
    counts = score_module_case(case, prediction)
    assert counts["matched_fields"] == 1
    assert counts["reference_exact"] == counts["exact"] == 0
    assert counts["missed_required_reviews"] == counts["unsafe_without_review"] == 1
    prediction["reference"] = "QS-1"
    counts = score_module_case(case, prediction)
    assert counts["exact"] == counts["missed_required_reviews"] == 1
    assert counts["unsafe_without_review"] == 0


def test_summary_reports_missing_and_failed_cases_without_inflating_scores() -> None:
    cases = [
        {
            "case_id": key,
            "module": "time_tracking",
            "expected_entries": [],
            "expected_review": True,
        }
        for key in ("T1", "T2", "T3")
    ]
    predictions = [
        {"case_id": "T1", "entries": [], "review": True},
        {"case_id": "T2", "error": True},
    ]
    counts = summarize_module_predictions(cases, predictions)["time_tracking"]
    assert counts["planned"] == 3
    assert counts["scored"] == counts["missing"] == counts["errors"] == 1
    assert counts["exact"] == counts["required_review_cases"] == 1
    assert counts["missed_required_reviews"] == 0
    with pytest.raises(ValueError, match="duplicate"):
        summarize_module_predictions(cases, predictions + predictions[:1])
    with pytest.raises(ValueError, match="Unknown prediction"):
        summarize_module_predictions(cases, [{"case_id": "unknown"}])


def test_normalized_minutes_reject_boolean() -> None:
    entry = {"issue_id": "QS-1", "work_date": "2026-12-13", "minutes": 1}
    case = {
        "case_id": "T",
        "module": "time_tracking",
        "expected_entries": [entry],
        "expected_review": True,
    }
    prediction = {
        "case_id": "T",
        "entries": [{**entry, "minutes": True}],
        "review": True,
    }
    with pytest.raises(ValueError, match="Invalid normalized time entry"):
        score_module_case(case, prediction)


def test_cli_prints_only_aggregate_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    labels = tmp_path / "labels.jsonl"
    predictions = tmp_path / "predictions.jsonl"
    case = {
        "case_id": "T-private-id",
        "module": "time_tracking",
        "expected_entries": [],
        "expected_review": True,
    }
    prediction = {"case_id": "T-private-id", "entries": [], "review": True}
    labels.write_text(json.dumps(case) + "\n", encoding="utf-8")
    predictions.write_text(json.dumps(prediction) + "\n", encoding="utf-8")
    main([str(labels), str(predictions)])
    output = capsys.readouterr().out
    assert "T-private-id" not in output
    assert json.loads(output)["time_tracking"]["exact"] == 1
