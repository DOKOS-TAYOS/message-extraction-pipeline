"""Synthetic tests for the experimental activity-local candidate veto."""

from dataclasses import replace
from datetime import date

import pytest
from pydantic import BaseModel

from app.providers import StructuredRequest
from app.time_catalog import Issue, TimeCatalog
from app.time_task import TimeContext, TimeExtraction
from app.time_validation import TimeValidation, validate_time
from scripts.time_reference_extraction import ReferenceExtraction
from scripts.time_reference_scope import extract_time_references_scoped

DAY = date(2026, 12, 14)


def catalog(sender: str = "synthetic-worker") -> TimeCatalog:
    return TimeCatalog(
        users=frozenset({"U1", "U2"}),
        bindings=(("bridge", sender, "U1"),),
        projects=(("P", "Lab"),),
        epics=(),
        periods=(),
        issues=(
            Issue(
                "CAL-10",
                "P",
                "",
                "",
                "Calibración osciloscopio",
                "",
                ("calibración", "osciloscopio"),
            ),
            Issue("DOC-21", "P", "", "", "Manual de mantenimiento", "", ("manual",)),
            Issue("SECRET", "P", "", "", "private activity", "", ("private alias",)),
        ),
        assignments=frozenset({("U1", "CAL-10"), ("U1", "DOC-21"), ("U2", "SECRET")}),
    )


def row(evidence: str, candidate: str | None, duration: str = "D001") -> dict:
    return {
        "candidate": candidate,
        "duration_ref": duration,
        "date_ref": None,
        "evidence": evidence,
    }


class Capture:
    def __init__(self, rows: list[dict], intent: str = "log") -> None:
        self.rows = rows
        self.intent = intent
        self.request: StructuredRequest | None = None

    def generate(
        self, model: str, request: StructuredRequest
    ) -> tuple[BaseModel, dict]:
        assert self.request is None and model == "synthetic"
        self.request = request
        return ReferenceExtraction.model_validate(
            {"intent": self.intent, "activities": self.rows}
        ), {}


def execute(
    text: str,
    rows: list[dict],
    c: TimeCatalog | None = None,
    sender: str = "synthetic-worker",
    intent: str = "log",
) -> tuple[dict, TimeContext, TimeExtraction, TimeValidation]:
    c = c or catalog(sender)
    p = Capture(rows, intent)
    context, extraction, _ = extract_time_references_scoped(
        p, "synthetic", c, "bridge", sender, text, DAY
    )
    assert p.request is not None
    validation = validate_time(extraction, context, c)
    assert validation.requires_review
    return p.request.data, context, extraction, validation


@pytest.mark.parametrize("separator", ["; ", "\n", "\r\n"])
def test_swapped_candidates_vetoed_not_reassigned(separator: str) -> None:
    text = f"Manual: 12 min{separator}osciloscopio: 48 min"
    data, _, extraction, validation = execute(
        text, [row("Manual: 12 min", "C01"), row("osciloscopio: 48 min", "C02", "D002")]
    )
    assert data["activity_candidate_hints"] == [
        {"duration_ref": "D001", "candidate": "C02"},
        {"duration_ref": "D002", "candidate": "C01"},
    ]
    assert [a.candidate for a in extraction.activities] == [None, None]
    assert not validation.drafts and "unresolved_candidate" in validation.issues


def test_correct_associations_remain_valid_even_with_equal_durations() -> None:
    _, _, _, validation = execute(
        "Manual: 12 min; osciloscopio: 12 min",
        [row("Manual: 12 min", "C02"), row("osciloscopio: 12 min", "C01", "D002")],
    )
    assert [(d.issue_id, d.minutes) for d in validation.drafts] == [
        ("DOC-21", 12),
        ("CAL-10", 12),
    ]


def test_shortened_quote_does_not_hide_clause_task() -> None:
    _, _, extraction, validation = execute(
        "Manual: 12 min; osciloscopio: 48 min", [row("12 min", "C01")]
    )
    assert extraction.activities[0].candidate is None
    assert not validation.drafts


def test_shared_alias_is_not_a_unique_hint_or_accepted_candidate() -> None:
    c = catalog()
    c = replace(c, issues=(replace(c.issues[0], aliases=("manual",)), *c.issues[1:]))
    data, _, extraction, validation = execute(
        "Manual: 12 min", [row("Manual: 12 min", "C01")], c
    )
    assert data["activity_candidate_hints"] == []
    assert extraction.activities[0].candidate is None and not validation.drafts


def test_conflicting_explicit_id_and_alias_are_not_guessed() -> None:
    text = "CAL-10 manual 12 min"
    data, _, extraction, validation = execute(text, [row(text, "C01")])
    assert data["activity_candidate_hints"] == []
    assert extraction.activities[0].candidate is None and not validation.drafts


def test_no_new_candidate_when_model_abstains() -> None:
    data, _, extraction, validation = execute(
        "Manual: 12 min", [row("Manual: 12 min", None)]
    )
    assert data["activity_candidate_hints"] == [
        {"duration_ref": "D001", "candidate": "C01"}
    ]
    assert extraction.activities[0].candidate is None and not validation.drafts


def test_unassigned_metadata_does_not_enter_hints() -> None:
    data, _, _, validation = execute(
        "private alias: 12 min", [row("private alias: 12 min", "C01")]
    )
    assert data["candidates"] == [] and data["activity_candidate_hints"] == []
    assert "SECRET" not in str(data) and not validation.drafts


def test_masking_hides_duration_like_sender_before_hints() -> None:
    sender = "secret-25 min"
    text = f"{sender}: 18 minutos manual"
    data, _, _, validation = execute(
        text, [row("18 minutos manual", "C01")], sender=sender
    )
    assert sender not in str(data) and "25 min" not in str(data)
    assert data["activity_candidate_hints"] == [
        {"duration_ref": "D001", "candidate": "C01"}
    ]
    assert validation.drafts[0].minutes == 18


def test_multi_duration_without_delimiters_does_not_get_crossed_hint() -> None:
    text = "Manual 12 min y osciloscopio 48 min"
    data, _, _, validation = execute(
        text, [row("Manual 12 min", "C02"), row("osciloscopio 48 min", "C01", "D002")]
    )
    assert data["activity_candidate_hints"] == []
    assert len(validation.drafts) == 2


def test_unknown_reference_remains_unresolved() -> None:
    _, _, extraction, validation = execute(
        "Manual: 12 min", [row("Manual: 12 min", "C99")]
    )
    assert extraction.activities[0].candidate == "C99"
    assert not validation.drafts and "unresolved_candidate" in validation.issues


def test_revocation_remains_effective() -> None:
    c = catalog()
    _, context, extraction, _ = execute(
        "Manual: 12 min", [row("Manual: 12 min", "C01")], c
    )
    validation = validate_time(extraction, context, replace(c, assignments=frozenset()))
    assert not validation.drafts and "unauthorized_candidate" in validation.issues


def test_non_log_remains_non_log() -> None:
    _, _, extraction, validation = execute(
        "Mañana 12 min manual", [], intent="non_time"
    )
    assert extraction.intent == "non_time" and not validation.drafts


def test_invalid_duration_remains_invalid() -> None:
    _, _, _, validation = execute(
        "Manual: 20 a 25 min", [row("Manual: 20 a 25 min", "C01")]
    )
    assert not validation.drafts and "invalid_duration_evidence" in validation.issues


def test_veto_does_not_rescue_over_limit_daily_total() -> None:
    # A wrong mapping would normally be vetoed; suppressing it here could
    # accidentally permit the other row despite the original 25-hour total.
    _, _, _, validation = execute(
        "Manual: 13 horas; osciloscopio: 12 horas",
        [row("Manual: 13 horas", "C01"), row("osciloscopio: 12 horas", "C01", "D002")],
    )
    assert not validation.drafts
    assert "daily_minutes_exceeded" in validation.issues


@pytest.mark.parametrize("reference", ["SECRET", "SECRET."])
def test_explicit_unassigned_issue_cannot_be_mapped_to_authorized_candidate(
    reference: str,
) -> None:
    text = f"Manual: 12 min; {reference} 48 min"
    data, _, extraction, validation = execute(
        text, [row("Manual: 12 min", "C01"), row("48 min", "C01", "D002")]
    )
    assert all(item["issue_id"] != "SECRET" for item in data["candidates"])
    assert "private activity" not in str(data) and "private alias" not in str(data)
    assert data["activity_candidate_hints"] == [
        {"duration_ref": "D001", "candidate": "C01"}
    ]
    assert [a.candidate for a in extraction.activities] == ["C01", None]
    assert [(d.issue_id, d.minutes) for d in validation.drafts] == [("DOC-21", 12)]
    assert "unresolved_candidate" in validation.issues
    assert "uncovered_duration" in validation.issues


def test_unassigned_id_prefix_is_not_an_exact_conflict() -> None:
    text = "Manual de SECRET-EXT: 12 min"
    _, _, extraction, validation = execute(text, [row(text, "C01")])
    assert extraction.activities[0].candidate == "C01"
    assert len(validation.drafts) == 1


def test_unassigned_id_veto_does_not_rescue_over_limit_daily_total() -> None:
    _, _, _, validation = execute(
        "Manual: 13 horas; SECRET: 12 horas",
        [row("Manual: 13 horas", "C01"), row("12 horas", "C01", "D002")],
    )
    assert not validation.drafts
    assert "daily_minutes_exceeded" in validation.issues


def test_unassigned_id_does_not_veto_other_activity_in_multi_duration_clause() -> None:
    text = "Manual 12 min y SECRET 48 min"
    _, _, extraction, validation = execute(
        text, [row("Manual 12 min", "C01"), row("SECRET 48 min", "C01", "D002")]
    )
    assert [a.candidate for a in extraction.activities] == ["C01", None]
    assert [(d.issue_id, d.minutes) for d in validation.drafts] == [("DOC-21", 12)]
