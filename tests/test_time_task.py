"""Time-only extraction, scoped projection and deterministic evidence checks."""

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from app.providers import StructuredRequest
from app.time_catalog import load_time_catalog
from app.time_task import TimeExtraction, build_time_request, extract_time
from app.time_validation import parse_minutes, validate_time

FIXTURES = Path(__file__).parent / "fixtures" / "time_tracking"
DAY = date(2026, 12, 13)
TEXT = "Ayer 25 minutos redactando informe"


def activity(**changes):
    return {
        "candidate": "C01",
        "minutes": 25,
        "work_date": "2026-12-12",
        "date_evidence": "Ayer",
        "duration_evidence": "25 minutos",
        "evidence": "25 minutos redactando informe",
        **changes,
    }


def extraction(*activities, intent="log"):
    return TimeExtraction.model_validate(
        {"intent": intent, "activities": list(activities)}
    )


def context(text=TEXT):
    catalog = load_time_catalog(FIXTURES)
    local, request = build_time_request(catalog, "bridge", "synthetic-a", text, DAY)
    return catalog, local, request


def test_projection_and_valid_draft() -> None:
    catalog, local, request = context()
    assert request.name == "time_extraction"
    assert request.data["candidates"][0]["reference"] == "C01"
    assert local.references[0] == ("C01", "QS-1")
    assert "MEET-1" not in str(request.data)
    assert "synthetic-a" not in str(request.data)
    result = validate_time(extraction(activity()), local, catalog)
    assert result.requires_review and not result.issues
    assert len(result.drafts) == 1
    assert result.drafts[0].issue_id == "QS-1"
    assert result.drafts[0].minutes == 25
    assert result.drafts[0].work_date == date(2026, 12, 12)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("40 minutos", 40),
        ("1,5 horas", 90),
        ("1 hora y 25 minutos", 85),
        ("0.1 h", 6),
        ("0.01 h", None),
        ("1.000 h", None),
        ("1 hora 60 minutos", None),
        ("1,5 horas 20 minutos", None),
        ("-25 minutos", None),
        ("25", None),
        ("0 min", None),
        ("25 horas", None),
    ],
)
def test_parse_minutes(text, expected) -> None:
    assert parse_minutes(text) == expected


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"minutes": 26}, "invalid_duration_evidence"),
        ({"duration_evidence": "5 minutos"}, "invalid_duration_evidence"),
        ({"work_date": "2026-12-13"}, "invalid_date_evidence"),
        ({"date_evidence": "hoy"}, "invalid_date_evidence"),
        ({"evidence": "invented"}, "invalid_activity_evidence"),
        ({"candidate": "QS-1"}, "unresolved_candidate"),
        ({"candidate": "C99"}, "unresolved_candidate"),
    ],
)
def test_unsupported_rows_are_not_drafts(changes, code) -> None:
    catalog, local, _ = context()
    result = validate_time(extraction(activity(**changes)), local, catalog)
    assert not result.drafts and code in result.issues


def test_duplicate_evidence_and_revoked_assignment() -> None:
    catalog, local, _ = context()
    result = validate_time(extraction(activity(), activity()), local, catalog)
    assert len(result.drafts) == 1
    assert "overlapping_evidence" in result.issues
    revoked = replace(catalog, assignments=frozenset())
    result = validate_time(extraction(activity()), local, revoked)
    assert not result.drafts and "unauthorized_candidate" in result.issues


def test_implicit_date_requires_review() -> None:
    catalog, local, _ = context("25 minutos redactando informe")
    result = validate_time(
        extraction(activity(work_date=None, date_evidence=None)), local, catalog
    )
    assert result.drafts[0].work_date == DAY
    assert result.issues == ("implicit_date",)
    assert result.requires_review


@pytest.mark.parametrize("intent", ["correction", "new_issue", "ambiguous", "non_time"])
def test_other_intents_cannot_produce_time_drafts(intent) -> None:
    catalog, local, _ = context()
    result = validate_time(extraction(activity(), intent=intent), local, catalog)
    assert not result.drafts


def test_schema_rejects_non_integer_and_extra_fields() -> None:
    for changes in ({"minutes": "25"}, {"minutes": True}, {"extra": "x"}):
        with pytest.raises(ValidationError):
            extraction(activity(**changes))


def test_multiple_activities_and_historical_period() -> None:
    text = "Hoy 25 minutos de informe; 40 minutos de actas Qualcomm"
    catalog, local, _ = context(text)
    refs = {issue: ref for ref, issue in local.references}
    result = validate_time(
        extraction(
            activity(
                candidate=refs["QS-1"],
                work_date=DAY.isoformat(),
                date_evidence="Hoy",
                evidence="25 minutos de informe",
            ),
            activity(
                candidate=refs["MEET-2"],
                minutes=40,
                work_date=DAY.isoformat(),
                date_evidence="Hoy",
                duration_evidence="40 minutos",
                evidence="40 minutos de actas Qualcomm",
            ),
        ),
        local,
        catalog,
    )
    assert sum(d.minutes for d in result.drafts) == 65
    assert "outside_period" in result.issues


def test_provider_boundary_masks_sender_and_restores_evidence() -> None:
    catalog = load_time_catalog(FIXTURES)
    text = "synthetic-a: 25 minutos redactando informe"

    class FakeProvider:
        def generate(
            self, model: str, request: StructuredRequest
        ) -> tuple[BaseModel, dict[str, int]]:
            assert model == "synthetic"
            assert "synthetic-a" not in str(request.data)
            assert "MEET-1" not in str(request.data)
            candidate = request.data["activity_candidate_hints"][0]["candidate"]
            return request.schema.model_validate(
                {
                    "intent": "log",
                    "activities": [
                        {
                            "candidate": candidate,
                            "duration_ref": request.data["durations"][0]["reference"],
                            "date_ref": None,
                            "evidence": request.data["message"],
                        }
                    ],
                }
            ), {"input_tokens": 1, "output_tokens": 2}

    local, response, usage = extract_time(
        FakeProvider(), "synthetic", catalog, "bridge", "synthetic-a", text, DAY
    )
    assert response.activities[0].evidence == text
    assert usage["output_tokens"] == 2
    assert validate_time(response, local, catalog).drafts[0].minutes == 25


@pytest.mark.parametrize(
    "text",
    [
        "Ayer -25 minutos redactando informe",
        "Ayer − 25 minutos redactando informe",
        "Ayer 125 minutos redactando informe",
        "Ayer 1 hora y 25 minutos redactando informe",
    ],
)
def test_truncated_duration_quote_rejected(text: str) -> None:
    catalog, local, _ = context(text)
    result = validate_time(extraction(activity()), local, catalog)
    assert not result.drafts and "invalid_duration_evidence" in result.issues


def test_truncated_date_quote_rejected() -> None:
    catalog, local, _ = context("Anteayer 25 minutos redactando informe")
    result = validate_time(extraction(activity(date_evidence="ayer")), local, catalog)
    assert not result.drafts and "invalid_date_evidence" in result.issues


def test_future_date_rejected() -> None:
    catalog, local, _ = context("2026-12-14 25 minutos redactando informe")
    result = validate_time(
        extraction(activity(work_date="2026-12-14", date_evidence="2026-12-14")),
        local,
        catalog,
    )
    assert not result.drafts and "future_date" in result.issues


def test_daily_limit_rejects_all_rows() -> None:
    catalog, local, _ = context("Hoy 13 horas informe; 12 horas actas Qualcomm")
    refs = {issue: ref for ref, issue in local.references}
    result = validate_time(
        extraction(
            activity(
                candidate=refs["QS-1"],
                minutes=780,
                work_date=DAY.isoformat(),
                date_evidence="Hoy",
                duration_evidence="13 horas",
                evidence="13 horas informe",
            ),
            activity(
                candidate=refs["MEET-2"],
                minutes=720,
                work_date=DAY.isoformat(),
                date_evidence="Hoy",
                duration_evidence="12 horas",
                evidence="12 horas actas Qualcomm",
            ),
        ),
        local,
        catalog,
    )
    assert not result.drafts and "daily_minutes_exceeded" in result.issues


def test_projection_bounds_long_fields_without_truncating() -> None:
    catalog = load_time_catalog(FIXTURES)
    template = catalog.issues[0]
    issues = tuple(
        replace(template, id=f"Q-{i:02}", description="x" * 300) for i in range(30)
    )
    catalog = replace(
        catalog,
        issues=issues,
        assignments=frozenset(("U1", issue.id) for issue in issues),
    )
    local, request = build_time_request(
        catalog, "bridge", "synthetic-a", "informe", DAY
    )
    assert len(local.references) == len(request.data["candidates"]) == 25
    assert all(c["description"] == "" for c in request.data["candidates"])


def test_unreported_activity_blocks_complete_review() -> None:
    text = "Ayer 25 minutos redactando informe; 40 minutos actas Qualcomm"
    catalog, local, _ = context(text)
    refs = {issue: ref for ref, issue in local.references}
    result = validate_time(extraction(activity(candidate=refs["QS-1"])), local, catalog)
    assert len(result.drafts) == 1
    assert "uncovered_duration" in result.issues


def test_sender_rebinding_invalidates_extraction_context() -> None:
    catalog, local, _ = context()
    rebound = replace(
        catalog,
        bindings=(("bridge", "synthetic-a", "U2"),),
        assignments=frozenset({("U2", "QS-1")}),
    )
    with pytest.raises(PermissionError, match="identity has changed"):
        validate_time(extraction(activity()), local, rebound)


@pytest.mark.parametrize(
    "text",
    [
        "Anteayer 25 minutos redactando informe",
        "El lunes 25 minutos redactando informe",
        "2026-12-10 25 minutos redactando informe",
    ],
)
def test_omitted_explicit_date_is_not_implicit_today(text: str) -> None:
    catalog, local, _ = context(text)
    result = validate_time(
        extraction(activity(work_date=None, date_evidence=None)), local, catalog
    )
    assert not result.drafts and "missing_date_evidence" in result.issues


def test_range_is_not_a_single_duration() -> None:
    catalog, local, _ = context("Ayer 20 a 25 minutos redactando informe")
    result = validate_time(extraction(activity()), local, catalog)
    assert not result.drafts and "invalid_duration_evidence" in result.issues
