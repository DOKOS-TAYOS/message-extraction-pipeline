"""Offline M5 report extraction, review and deterministic rendering."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from app.providers import StructuredRequest
from app.report_store import ReportStore
from app.report_task import (
    ReportContext,
    ReportExtraction,
    ReportFact,
    build_report_request,
    extract_report,
    validate_report,
)
from app.time_catalog import TimeCatalog, load_time_catalog
from app.time_store import TimeStore

FIXTURES = Path(__file__).parent / "fixtures" / "time_tracking"
DAY = date(2026, 12, 13)
TEXT = "synthetic-a revisó la documentación\nNo se terminó la prueba\nMedición: 3 mm"


def example() -> tuple[TimeCatalog, ReportContext, ReportExtraction]:
    catalog = load_time_catalog(FIXTURES)
    context, _ = build_report_request(
        catalog, "bridge", "synthetic-a", "QS-1", TEXT, DAY
    )
    result = ReportExtraction(
        facts=[
            ReportFact(line=1, kind="activity", evidence=TEXT.splitlines()[0]),
            ReportFact(line=2, kind="status", evidence=TEXT.splitlines()[1]),
            ReportFact(line=3, kind="measurement", evidence=TEXT.splitlines()[2]),
        ]
    )
    return catalog, context, result


def test_masked_provider_and_local_reference() -> None:
    catalog, _, expected = example()

    class FakeProvider:
        def generate(
            self, model: str, request: StructuredRequest
        ) -> tuple[BaseModel, dict]:
            assert request.name == "work_report"
            assert "synthetic-a" not in str(request.data)
            assert "QS-1" not in str(request.data)
            assert "MEET-1" not in str(request.data)
            return (
                ReportExtraction(
                    facts=[
                        ReportFact(
                            line=line["line"],
                            kind=kind,
                            evidence=line["text"],
                        )
                        for line, kind in zip(
                            request.data["lines"],
                            ("activity", "status", "measurement"),
                            strict=True,
                        )
                    ]
                ),
                {"output_tokens": 20},
            )

    context, extraction, usage = extract_report(
        FakeProvider(), "mock", catalog, "bridge", "synthetic-a", "QS-1", TEXT, DAY
    )
    assert extraction == expected
    assert not validate_report(context, extraction, catalog)
    assert usage["output_tokens"] == 20
    with pytest.raises(PermissionError):
        build_report_request(catalog, "bridge", "synthetic-a", "MEET-1", TEXT, DAY)


def test_persistent_review_and_render(tmp_path: Path) -> None:
    catalog, context, result = example()
    store = ReportStore(tmp_path / "reports.sqlite3")
    draft = store.stage("m1", context, result, catalog)
    assert store.stage("m1", context, result, catalog) == draft
    with pytest.raises(ValueError, match="approved"):
        store.render(draft, catalog)
    reopened = ReportStore(store.path)
    assert reopened.review(draft, catalog).state == "review"
    revision = reopened.revise(draft, 0, result, catalog, actor="op")
    with pytest.raises(ValueError, match="Stale"):
        reopened.resolve(draft, 0, catalog, actor="op", approve=True)
    reopened.resolve(draft, revision, catalog, actor="op", approve=True)
    reopened.resolve(draft, revision, catalog, actor="op", approve=True)
    json_bytes, text_bytes = reopened.render(draft, catalog)
    assert reopened.render(draft, catalog) == (json_bytes, text_bytes)
    data = json.loads(json_bytes)
    assert data["reference_id"] == "QS-1"
    assert data["received_date"] == DAY.isoformat()
    assert data["facts"][1]["evidence"] == "No se terminó la prueba"
    assert "3 mm" in text_bytes.decode()
    assert "sender" not in data
    with pytest.raises(ValueError, match="closed"):
        reopened.revise(draft, revision, result, catalog, actor="op")


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("invented", "unsupported_evidence"),
        ("omitted", "uncovered_lines"),
        ("uncertain", "uncertain_claim"),
        ("duplicate", "duplicate_evidence"),
        ("no_activity", "missing_activity"),
    ],
)
def test_invalid_facts_require_review(tmp_path: Path, change: str, code: str) -> None:
    catalog, context, result = example()
    if change == "invented":
        result.facts[1].evidence = "Se terminó la prueba"
    elif change == "omitted":
        result.facts.pop()
    elif change == "uncertain":
        result.facts[1].kind = "uncertain"
    elif change == "duplicate":
        result.facts.append(result.facts[0])
    else:
        result.facts[0].kind = "other"
    store = ReportStore(tmp_path / "reports.sqlite3")
    draft = store.stage("m1", context, result, catalog)
    assert code in store.review(draft, catalog).issues
    with pytest.raises(ValueError, match="Unresolved"):
        store.resolve(draft, 0, catalog, actor="op", approve=True)
    store.resolve(draft, 0, catalog, actor="op", approve=False)
    with pytest.raises(ValueError, match="approved"):
        store.render(draft, catalog)


def test_revocation_and_database_identity(tmp_path: Path) -> None:
    catalog, context, result = example()
    store = ReportStore(tmp_path / "reports.sqlite3")
    draft = store.stage("m1", context, result, catalog)
    revoked = replace(catalog, assignments=frozenset())
    with pytest.raises(PermissionError):
        store.resolve(draft, 0, revoked, actor="op", approve=True)
    store.resolve(draft, 0, catalog, actor="op", approve=True)
    with pytest.raises(PermissionError):
        store.render(draft, revoked)
    time_store = TimeStore(tmp_path / "time.sqlite3")
    with pytest.raises(ValueError, match="Incompatible"):
        ReportStore(time_store.path)
    with pytest.raises(ValueError, match="Incompatible"):
        TimeStore(store.path)
    with pytest.raises(ValidationError):
        ReportFact(line=True, kind="activity", evidence="test")
