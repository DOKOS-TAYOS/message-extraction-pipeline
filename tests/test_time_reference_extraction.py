"""Synthetic reference-path tests; no provider network or holdout access."""

from dataclasses import replace
from datetime import date
from typing import Callable

import pytest
from pydantic import BaseModel, ValidationError

from app.providers import StructuredRequest
from app.time_catalog import Issue, TimeCatalog
from app.time_validation import TimeValidation, validate_time
from scripts.time_reference_extraction import (
    ReferenceExtraction,
    extract_time_references,
    reference_table,
)

DAY = date(2026, 12, 14)


def catalog(sender: str = "synthetic-worker") -> TimeCatalog:
    return TimeCatalog(
        users=frozenset({"U1", "U2"}),
        bindings=(("bridge", sender, "U1"),),
        projects=(("P", "Lab"),),
        epics=(),
        periods=(),
        issues=(
            Issue("A1", "P", "", "", "calibration", "", ("calibración",)),
            Issue("B1", "P", "", "", "manual", "", ()),
            Issue("SECRET", "P", "", "", "private activity", "", ()),
        ),
        assignments=frozenset({("U1", "A1"), ("U1", "B1"), ("U2", "SECRET")}),
    )


def row(evidence: str, **changes: str | None) -> dict:
    return {
        "candidate": "C01",
        "duration_ref": "D001",
        "date_ref": None,
        "evidence": evidence,
        **changes,
    }


class FakeProvider:
    def __init__(self, respond: Callable[[StructuredRequest], dict]) -> None:
        self.respond = respond
        self.calls = 0

    def generate(
        self, model: str, request: StructuredRequest
    ) -> tuple[BaseModel, dict]:
        self.calls += 1
        assert model == "synthetic"
        assert request.schema is ReferenceExtraction
        assert "SECRET" not in str(request.data)
        return ReferenceExtraction.model_validate(self.respond(request)), {
            "output_tokens": 1
        }


def execute(
    text: str, activities: list[dict], *, intent: str = "log"
) -> TimeValidation:
    c = catalog()
    p = FakeProvider(lambda _: {"intent": intent, "activities": activities})
    context, extraction, usage = extract_time_references(
        p, "synthetic", c, "bridge", "synthetic-worker", text, DAY
    )
    assert p.calls == 1 and usage["output_tokens"] == 1
    result = validate_time(extraction, context, c)
    assert result.requires_review
    return result


@pytest.mark.parametrize(
    ("message", "ref", "minutes", "day"),
    [
        ("25 minutos calibración", None, 25, DAY),
        ("1,5 horas calibración", None, 90, DAY),
        ("Ayer 1 h 20 min calibración", "F001", 80, date(2026, 12, 13)),
        ("Yesterday 22 minutes calibration", "F001", 22, date(2026, 12, 13)),
        ("2026-12-10: 55 minutos calibración", "F001", 55, date(2026, 12, 10)),
    ],
)
def test_reconstruction(message: str, ref: str | None, minutes: int, day: date) -> None:
    result = execute(message, [row(message, date_ref=ref)])
    assert len(result.drafts) == 1
    draft = result.drafts[0]
    assert (draft.issue_id, draft.minutes, draft.work_date) == ("A1", minutes, day)
    assert draft.evidence == message
    assert ("implicit_date" in result.issues) == (ref is None)


@pytest.mark.parametrize(
    ("message", "changes", "issue"),
    [
        (
            "25 minutos calibración",
            {"duration_ref": "D999"},
            "invalid_duration_evidence",
        ),
        ("25 minutos calibración", {"duration_ref": None}, "invalid_duration_evidence"),
        ("25 minutos calibración", {"date_ref": "F999"}, "invalid_date_evidence"),
        ("Ayer 25 minutos calibración", {}, "missing_date_evidence"),
        (
            "martes 25 minutos calibración",
            {"date_ref": "F001"},
            "invalid_date_evidence",
        ),
        ("2026-12-15 25 minutos calibración", {"date_ref": "F001"}, "future_date"),
        ("20 a 25 minutos calibración", {}, "invalid_duration_evidence"),
        ("− 25 minutos calibración", {}, "invalid_duration_evidence"),
        ("0.01 h calibración", {}, "invalid_duration_evidence"),
        ("25 minutos calibración", {"candidate": "SECRET"}, "unresolved_candidate"),
        ("25 minutos calibración", {"candidate": None}, "unresolved_candidate"),
        (
            "25 minutos calibración",
            {"evidence": "5 minutos calibración"},
            "invalid_duration_evidence",
        ),
    ],
)
def test_invalid_references_block(
    message: str, changes: dict[str, str | None], issue: str
) -> None:
    activity = row(message)
    activity.update(changes)
    result = execute(message, [activity])
    assert not result.drafts and issue in result.issues


def test_repeated_duration_reference_is_position_bound() -> None:
    message = "25 minutos calibración; 25 minutos manual"
    result = execute(message, [row("25 minutos calibración", duration_ref="D002")])
    assert not result.drafts
    assert "invalid_duration_evidence" in result.issues


def test_single_explicit_date_applies_to_multiple_activity_spans() -> None:
    message = "Ayer 25 minutos calibración; 30 minutos manual"
    result = execute(
        message,
        [
            row("Ayer 25 minutos calibración", date_ref="F001"),
            row(
                "30 minutos manual",
                candidate="C02",
                duration_ref="D002",
                date_ref="F001",
            ),
        ],
    )
    assert len(result.drafts) == 2
    assert {d.issue_id for d in result.drafts} == {"A1", "B1"}
    assert {d.work_date for d in result.drafts} == {date(2026, 12, 13)}


def test_repeated_same_date_references_follow_activity_positions() -> None:
    message = "Hoy 25 minutos calibración; Hoy 30 minutos manual"
    result = execute(
        message,
        [
            row("Hoy 25 minutos calibración", date_ref="F001"),
            row(
                "Hoy 30 minutos manual",
                candidate="C02",
                duration_ref="D002",
                date_ref="F002",
            ),
        ],
    )
    assert [
        (draft.issue_id, draft.minutes, draft.work_date) for draft in result.drafts
    ] == [
        ("A1", 25, DAY),
        ("B1", 30, DAY),
    ]


def test_distinct_date_references_follow_activity_positions() -> None:
    message = "Ayer 25 minutos calibración; Hoy 30 minutos manual"
    result = execute(
        message,
        [
            row("Ayer 25 minutos calibración", date_ref="F001"),
            row(
                "Hoy 30 minutos manual",
                candidate="C02",
                duration_ref="D002",
                date_ref="F002",
            ),
        ],
    )
    assert [
        (draft.issue_id, draft.minutes, draft.work_date) for draft in result.drafts
    ] == [
        ("A1", 25, date(2026, 12, 13)),
        ("B1", 30, DAY),
    ]


def test_repeated_date_reference_from_another_activity_is_rejected() -> None:
    message = "Hoy 25 minutos calibración; Hoy 30 minutos manual"
    result = execute(
        message,
        [row("Hoy 25 minutos calibración", date_ref="F002")],
    )
    assert not result.drafts
    assert "invalid_date_evidence" in result.issues


def test_wrong_date_from_other_activity_is_not_accepted() -> None:
    message = "Ayer 25 minutos calibración; Hoy 30 minutos manual"
    result = execute(message, [row("Ayer 25 minutos calibración", date_ref="F002")])
    assert not result.drafts and "invalid_date_evidence" in result.issues


def test_two_dates_inside_activity_are_ambiguous() -> None:
    message = "Ayer u Hoy 25 minutos calibración"
    result = execute(message, [row(message, date_ref="F001")])
    assert not result.drafts and "invalid_date_evidence" in result.issues


def test_duplicate_activity_does_not_duplicate_entries() -> None:
    message = "25 minutos calibración"
    result = execute(message, [row(message), row(message)])
    assert len(result.drafts) == 1 and "overlapping_evidence" in result.issues


def test_non_log_does_not_create_drafts() -> None:
    result = execute("Mañana 25 minutos calibración", [], intent="non_time")
    assert not result.drafts and result.issues == ("intent_non_time",)


def test_inconsistent_new_issue_does_not_become_eligible() -> None:
    message = "Crea una tarea: calibración; 25 minutos calibración"
    with pytest.raises(ValueError, match="Non-log intent with activities"):
        execute(message, [row(message)], intent="new_issue")


def test_reference_limit_is_not_silently_truncated() -> None:
    with pytest.raises(ValueError, match="Too many"):
        reference_table("25 min; " * 129)


def test_extra_model_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        ReferenceExtraction.model_validate(
            {"intent": "log", "activities": [{**row("25 minutos"), "minutes": 25}]}
        )


def test_masking_before_reference_projection() -> None:
    # The sender string itself contains a duration-like substring. Projecting
    # references from the original message could disclose part of that identity.
    sender = "secret-25 min"
    message = f"{sender}: 18 minutos calibración"
    c = catalog(sender)

    def respond(request: StructuredRequest) -> dict:
        assert sender not in str(request.data)
        assert "25 min" not in str(request.data)
        assert request.data["durations"] == [
            {"reference": "D001", "quote": "18 minutos"}
        ]
        assert "[PII_SENDER_" in request.data["message"]
        return {"intent": "log", "activities": [row("18 minutos calibración")]}

    p = FakeProvider(respond)
    context, extraction, _ = extract_time_references(
        p, "synthetic", c, "bridge", sender, message, DAY
    )
    result = validate_time(extraction, context, c)
    assert result.requires_review
    assert len(result.drafts) == 1 and result.drafts[0].minutes == 18


def test_current_authorization_is_rechecked() -> None:
    c = catalog()
    message = "25 minutos calibración"
    p = FakeProvider(lambda _: {"intent": "log", "activities": [row(message)]})
    context, extraction, _ = extract_time_references(
        p, "synthetic", c, "bridge", "synthetic-worker", message, DAY
    )
    revoked = replace(c, assignments=frozenset())
    result = validate_time(extraction, context, revoked)
    assert not result.drafts and "unauthorized_candidate" in result.issues


def test_restores_only_known_pseudonyms() -> None:
    fake = "[PII_SENDER_" + "0" * 32 + "]"
    with pytest.raises(ValueError, match="Unknown pseudonym"):
        execute("25 minutos calibración", [row(fake)])


def test_model_can_flag_unrecognized_explicit_date() -> None:
    message = "La semana pasada 25 minutos calibración"
    result = execute(message, [row(message, date_ref="UNRESOLVED")])
    assert not result.drafts and "invalid_date_evidence" in result.issues


def test_daily_limit_is_preserved() -> None:
    message = "13 horas calibración; 12 horas manual"
    result = execute(
        message,
        [
            row("13 horas calibración"),
            row("12 horas manual", candidate="C02", duration_ref="D002"),
        ],
    )
    assert not result.drafts and "daily_minutes_exceeded" in result.issues


def test_unbound_sender_never_reaches_provider() -> None:
    p = FakeProvider(lambda _: {"intent": "non_time", "activities": []})
    with pytest.raises(PermissionError):
        extract_time_references(
            p, "synthetic", catalog(), "other", "synthetic-worker", "25 min manual", DAY
        )
    assert p.calls == 0


def test_model_evidence_restores_known_pseudonym() -> None:
    sender = "synthetic-worker"
    message = f"{sender}: 18 minutos calibración"

    def respond(request: StructuredRequest) -> dict:
        return {"intent": "log", "activities": [row(request.data["message"])]}

    c = catalog(sender)
    context, extraction, _ = extract_time_references(
        FakeProvider(respond), "synthetic", c, "bridge", sender, message, DAY
    )
    result = validate_time(extraction, context, c)
    assert result.requires_review
    assert len(result.drafts) == 1 and result.drafts[0].evidence == message


def test_hidden_date_marker_cannot_make_visible_date_global() -> None:
    sender = "secret-ayer"
    message = f"{sender}: Hoy 18 minutos calibración"
    c = catalog(sender)

    def respond(request: StructuredRequest) -> dict:
        assert request.data["dates"] == [{"reference": "F001", "quote": "Hoy"}]
        return {
            "intent": "log",
            "activities": [row("Hoy 18 minutos calibración", date_ref="F001")],
        }

    context, extraction, _ = extract_time_references(
        FakeProvider(respond), "synthetic", c, "bridge", sender, message, DAY
    )
    result = validate_time(extraction, context, c)
    assert not result.drafts and "invalid_date_evidence" in result.issues
