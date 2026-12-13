"""Synthetic M4 drafts and supervised reconciliation without remote writes."""

import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.issue_drafts import IssueDraftStore, IssueProposal, prepare_issue_proposal
from app.time_catalog import TimeCatalog, load_time_catalog
from app.time_export import export_period
from app.time_store import TimeStore
from app.time_task import TimeExtraction, build_time_request

FIXTURES = Path(__file__).parent / "fixtures" / "time_tracking"
DAY = date(2026, 12, 13)
TEXT = "Crea una tarea: Revisar informe\nComprobar referencias"


def setup(tmp_path: Path) -> tuple[TimeCatalog, TimeStore, int, IssueProposal]:
    catalog = load_time_catalog(FIXTURES)
    store = TimeStore(tmp_path / "time.sqlite3")
    context, _ = build_time_request(catalog, "bridge", "synthetic-a", TEXT, DAY)
    batch = store.stage(
        "m1", context, TimeExtraction(intent="new_issue", activities=[]), catalog
    )
    proposal = prepare_issue_proposal(TEXT, project_id="P1", epic_id="E1")
    return catalog, store, batch, proposal


def test_draft_persists_and_reconciles_without_hours(tmp_path: Path) -> None:
    catalog, store, batch, proposal = setup(tmp_path)
    drafts = IssueDraftStore(store)
    pending = drafts.stage(batch, 0, proposal, catalog, actor="operator")
    assert pending.provisional_id == f"draft:{batch}"
    assert pending.state == "pending" and pending.revision == 0
    assert store.review(batch, catalog).state == "rejected"
    reopened = IssueDraftStore(TimeStore(store.path))
    assert reopened.stage(batch, 0, proposal, catalog, actor="operator") == pending
    assert reopened.get(batch, catalog) == pending
    result = reopened.resolve(
        batch, 0, catalog, actor="operator", target_issue_id="QS-1"
    )
    assert result.state == "reconciled" and result.revision == 1
    assert result.provisional_id == pending.provisional_id
    assert (
        reopened.resolve(batch, 0, catalog, actor="operator", target_issue_id="QS-1")
        == result
    )
    assert export_period(store, catalog, "bridge", "synthetic-a", "S1").entry_count == 0
    with pytest.raises(ValueError, match="Stale"):
        reopened.resolve(batch, 0, catalog, actor="operator", target_issue_id=None)


@pytest.mark.parametrize(
    "text",
    [
        "No crees una tarea: Revisar informe",
        "Revisé el informe durante 25 minutos",
        "No encuentro una tarea: Revisar informe",
        "¿Podríamos crear una tarea?",
    ],
)
def test_requires_explicit_request(text: str) -> None:
    with pytest.raises(ValueError, match="explicit"):
        prepare_issue_proposal(text, project_id="P1", epic_id="E1")


def test_draft_schema_and_source_evidence(tmp_path: Path) -> None:
    catalog, store, batch, proposal = setup(tmp_path)
    drafts = IssueDraftStore(store)
    with pytest.raises(ValidationError):
        IssueProposal.model_validate(proposal.model_dump() | {"minutes": 25})
    invented = proposal.model_copy(update={"title": "Invented task"})
    with pytest.raises(ValueError, match="match explicit"):
        drafts.stage(batch, 0, invented, catalog, actor="operator")
    assert store.review(batch, catalog).state == "review"
    with pytest.raises(PermissionError):
        drafts.stage(
            batch,
            0,
            proposal.model_copy(update={"project_id": "P9"}),
            catalog,
            actor="operator",
        )


def test_reconciliation_checks_current_scope(tmp_path: Path) -> None:
    catalog, store, batch, proposal = setup(tmp_path)
    drafts = IssueDraftStore(store)
    drafts.stage(batch, 0, proposal, catalog, actor="operator")
    with pytest.raises(ValueError, match="outside draft scope"):
        drafts.resolve(batch, 0, catalog, actor="operator", target_issue_id="MEET-2")
    revoked = replace(catalog, assignments=frozenset())
    with pytest.raises(PermissionError):
        drafts.resolve(batch, 0, revoked, actor="operator", target_issue_id="QS-1")
    rebound = replace(catalog, bindings=(("bridge", "synthetic-a", "U2"),))
    with pytest.raises(PermissionError):
        drafts.resolve(batch, 0, rebound, actor="operator", target_issue_id=None)
    assert (
        drafts.resolve(batch, 0, revoked, actor="operator", target_issue_id=None).state
        == "rejected"
    )


def test_exact_v3_migration_preserves_review(tmp_path: Path) -> None:
    catalog, store, batch, proposal = setup(tmp_path)
    with closing(sqlite3.connect(store.path)) as db:
        db.execute("DROP TABLE issue_drafts")
        db.execute("PRAGMA user_version=3")
        db.commit()
    reopened = TimeStore(store.path)
    assert reopened.review(batch, catalog).state == "review"
    assert (
        IssueDraftStore(reopened)
        .stage(batch, 0, proposal, catalog, actor="operator")
        .state
        == "pending"
    )
