"""Durable time review with independent SQLite identity and atomic approval."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from app.time_catalog import load_time_catalog
from app.time_store import APPLICATION_ID, TimeStore
from app.time_task import TimeExtraction, build_time_request

FIXTURES = Path(__file__).parent / "fixtures" / "time_tracking"
DAY = date(2026, 12, 13)


def example(text="Hoy 25 minutos informe", minutes=25):
    catalog = load_time_catalog(FIXTURES)
    context, _ = build_time_request(catalog, "bridge", "synthetic-a", text, DAY)
    result = TimeExtraction.model_validate(
        {
            "intent": "log",
            "activities": [
                {
                    "candidate": "C01",
                    "minutes": minutes,
                    "work_date": DAY.isoformat(),
                    "date_evidence": "Hoy",
                    "duration_evidence": f"{minutes} minutos",
                    "evidence": f"{minutes} minutos informe",
                }
            ],
        }
    )
    return catalog, context, result


def scalar(store: TimeStore, sql: str):
    with sqlite3.connect(store.path) as db:
        return db.execute(sql).fetchone()[0]


def test_stage_reopen_and_approval_retry(tmp_path: Path) -> None:
    catalog, context, result = example()
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = store.stage("m1", context, result, catalog)
    reopened = TimeStore(store.path)
    assert scalar(reopened, "PRAGMA application_id") == APPLICATION_ID
    assert reopened.stage("m1", context, result, catalog) == batch
    assert reopened.review(batch, catalog).state == "review"
    assert scalar(store, "SELECT COUNT(*) FROM time_entries") == 0
    entries = reopened.approve(batch, 0, catalog, actor="operator")
    assert len(entries) == 1 and entries[0].minutes == 25
    assert entries[0].user_id == "U1"
    assert reopened.approve(batch, 0, catalog, actor="operator") == entries
    assert scalar(store, "SELECT COUNT(*) FROM time_entries") == 1
    assert scalar(store, "SELECT COUNT(*) FROM time_audit") == 2


def test_revision_and_unresolved_review(tmp_path: Path) -> None:
    catalog, context, result = example()
    store = TimeStore(tmp_path / "time.sqlite3")
    invalid = result.model_copy(deep=True)
    invalid.activities[0].minutes = 30
    batch = store.stage("m1", context, invalid, catalog)
    with pytest.raises(ValueError, match="Unresolved"):
        store.approve(batch, 0, catalog, actor="operator")
    assert store.revise(batch, 0, result, catalog, actor="operator") == 1
    with pytest.raises(ValueError, match="Stale"):
        store.approve(batch, 0, catalog, actor="operator")
    assert store.approve(batch, 1, catalog, actor="operator")[0].minutes == 25
    with pytest.raises(ValueError, match="closed"):
        store.revise(batch, 1, result, catalog, actor="operator")
    assert scalar(store, "SELECT COUNT(*) FROM time_revisions") == 2


def test_revoked_assignment_and_rebinding(tmp_path: Path) -> None:
    catalog, context, result = example()
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = store.stage("m1", context, result, catalog)
    revoked = replace(catalog, assignments=frozenset())
    with pytest.raises(ValueError, match="Unresolved"):
        store.approve(batch, 0, revoked, actor="operator")
    rebound = replace(
        catalog,
        bindings=(("bridge", "synthetic-a", "U2"),),
        assignments=frozenset({("U2", "QS-1")}),
    )
    with pytest.raises(PermissionError, match="identity"):
        store.approve(batch, 0, rebound, actor="operator")
    assert scalar(store, "SELECT COUNT(*) FROM time_entries") == 0
    store.approve(batch, 0, catalog, actor="operator")
    with pytest.raises(PermissionError):
        store.approve(batch, 0, revoked, actor="operator")


def test_conflicting_message_and_reject(tmp_path: Path) -> None:
    catalog, context, result = example()
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = store.stage("m1", context, result, catalog)
    with pytest.raises(ValueError, match="Conflicting"):
        store.stage("m1", replace(context, text="changed"), result, catalog)
    store.reject(batch, 0, actor="operator")
    assert store.review(batch, catalog).state == "rejected"
    with pytest.raises(ValueError, match="closed"):
        store.approve(batch, 0, catalog, actor="operator")
    assert scalar(store, "SELECT COUNT(*) FROM time_entries") == 0


def test_explicit_warning_acknowledgement(tmp_path: Path) -> None:
    catalog, context, result = example("25 minutos informe")
    result.activities[0].date_evidence = None
    result.activities[0].work_date = None
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = store.stage("m1", context, result, catalog)
    with pytest.raises(ValueError, match="acknowledgement"):
        store.approve(batch, 0, catalog, actor="operator")
    entries = store.approve(
        batch, 0, catalog, actor="operator", accepted_warnings=("implicit_date",)
    )
    assert entries[0].minutes == 25
    assert scalar(store, "SELECT warnings FROM time_audit WHERE action='approve'") == (
        '["implicit_date"]'
    )


def test_missing_activity_cannot_be_acknowledged_away(tmp_path: Path) -> None:
    catalog, context, result = example(
        "Hoy 25 minutos informe; 40 minutos actas Qualcomm"
    )
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = store.stage("m1", context, result, catalog)
    with pytest.raises(ValueError, match="Unresolved"):
        store.approve(
            batch,
            0,
            catalog,
            actor="operator",
            accepted_warnings=("uncovered_duration",),
        )
    assert scalar(store, "SELECT COUNT(*) FROM time_entries") == 0


def test_concurrent_approval_is_idempotent(tmp_path: Path) -> None:
    catalog, context, result = example()
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = store.stage("m1", context, result, catalog)

    def approve(_):
        return store.approve(batch, 0, catalog, actor="operator")

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(approve, range(2))
    assert first == second
    assert scalar(store, "SELECT COUNT(*) FROM time_entries") == 1


def test_daily_limit_across_messages(tmp_path: Path) -> None:
    catalog, context, result = example("Hoy 1000 minutos informe", 1000)
    store = TimeStore(tmp_path / "time.sqlite3")
    first = store.stage("m1", context, result, catalog)
    second = store.stage("m2", context, result, catalog)
    store.approve(first, 0, catalog, actor="operator")
    with pytest.raises(ValueError, match="daily minutes"):
        store.approve(second, 0, catalog, actor="operator")
    assert scalar(store, "SELECT SUM(minutes) FROM time_entries") == 1000
    assert store.review(second, catalog).state == "review"


def test_failed_audit_rolls_back_approval(tmp_path: Path) -> None:
    catalog, context, result = example()
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = store.stage("m1", context, result, catalog)
    with sqlite3.connect(store.path) as db:
        db.execute(
            """CREATE TRIGGER stop_approval BEFORE INSERT ON time_audit
            WHEN NEW.action='approve'
            BEGIN SELECT RAISE(ABORT,'synthetic failure'); END"""
        )
    with pytest.raises(sqlite3.IntegrityError, match="synthetic failure"):
        store.approve(batch, 0, catalog, actor="operator")
    assert scalar(store, "SELECT COUNT(*) FROM time_entries") == 0
    assert store.review(batch, catalog).state == "review"


@pytest.mark.parametrize(
    "schema",
    [
        "CREATE TABLE jobs(id INTEGER PRIMARY KEY);",
        "PRAGMA application_id=1296388175;",
        "PRAGMA application_id=1296388180; PRAGMA user_version=99;",
    ],
)
def test_incompatible_database_is_not_modified(tmp_path: Path, schema: str) -> None:
    path = tmp_path / "time.sqlite3"
    db = sqlite3.connect(path)
    try:
        db.executescript(schema)
    finally:
        db.close()
    before = path.read_bytes()
    with pytest.raises(ValueError, match="Incompatible"):
        TimeStore(path)
    assert path.read_bytes() == before


def test_correction_revision_and_void(tmp_path: Path) -> None:
    catalog, context, result = example()
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = store.stage("m1", context, result, catalog)
    entry = store.approve(batch, 0, catalog, actor="operator")[0]
    kwargs = dict(
        actor="operator",
        reason="Synthetic reviewed correction",
        issue_id=entry.issue_id,
        work_date=DAY,
        minutes=40,
    )
    corrected = store.correct_entry(entry.id, 0, catalog, **kwargs)
    assert corrected is not None and corrected.minutes == 40
    assert corrected.id == entry.id
    assert store.correct_entry(entry.id, 0, catalog, **kwargs) == corrected
    assert store.approve(batch, 0, catalog, actor="operator") == (corrected,)
    with pytest.raises(ValueError, match="Stale"):
        store.correct_entry(entry.id, 0, catalog, **(kwargs | {"minutes": 41}))
    assert store.approved_entries(catalog, "bridge", "synthetic-a", DAY, DAY) == (
        corrected,
    )
    assert scalar(store, "SELECT minutes FROM time_entries") == 25
    assert scalar(store, "SELECT COUNT(*) FROM time_corrections") == 1
    assert (
        store.correct_entry(
            entry.id,
            1,
            catalog,
            actor="operator",
            reason="Synthetic duplicate",
            issue_id=None,
            work_date=None,
            minutes=None,
        )
        is None
    )
    assert store.approved_entries(catalog, "bridge", "synthetic-a", DAY, DAY) == ()
    assert store.approve(batch, 0, catalog, actor="operator") == ()
    assert scalar(store, "SELECT COUNT(*) FROM time_corrections") == 2


def test_reconcile_revoked_issue(tmp_path: Path) -> None:
    catalog, context, result = example()
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = store.stage("m1", context, result, catalog)
    entry = store.approve(batch, 0, catalog, actor="operator")[0]
    revoked = replace(catalog, assignments=frozenset({("U1", "MEET-2")}))
    with pytest.raises(PermissionError):
        store.approved_entries(revoked, "bridge", "synthetic-a", DAY, DAY)
    kwargs = dict(
        actor="operator",
        reason="Synthetic reassignment",
        issue_id="MEET-2",
        work_date=DAY,
        minutes=25,
    )
    with pytest.raises(ValueError, match="acknowledgement"):
        store.correct_entry(entry.id, 0, revoked, **kwargs)
    corrected = store.correct_entry(
        entry.id, 0, revoked, accept_outside_period=True, **kwargs
    )
    assert corrected is not None and corrected.issue_id == "MEET-2"
    assert store.approved_entries(revoked, "bridge", "synthetic-a", DAY, DAY) == (
        corrected,
    )
    assert scalar(store, "SELECT outside_period FROM time_corrections") == 1


def test_correction_daily_limit_and_binding(tmp_path: Path) -> None:
    catalog, context, result = example("Hoy 700 minutos informe", 700)
    store = TimeStore(tmp_path / "time.sqlite3")
    first = store.stage("m1", context, result, catalog)
    second = store.stage("m2", context, result, catalog)
    entry = store.approve(first, 0, catalog, actor="operator")[0]
    store.approve(second, 0, catalog, actor="operator")
    kwargs = dict(
        actor="operator",
        reason="Synthetic correction",
        issue_id=entry.issue_id,
        work_date=DAY,
        minutes=741,
    )
    with pytest.raises(ValueError, match="daily minutes"):
        store.correct_entry(entry.id, 0, catalog, **kwargs)
    rebound = replace(catalog, bindings=(("bridge", "synthetic-a", "U2"),))
    with pytest.raises(PermissionError, match="identity"):
        store.correct_entry(entry.id, 0, rebound, **kwargs)
    with pytest.raises(PermissionError):
        store.correct_entry(entry.id, 0, catalog, **(kwargs | {"issue_id": "MEET-1"}))
    assert scalar(store, "SELECT COUNT(*) FROM time_corrections") == 0


def test_migrate_exact_version_one(tmp_path: Path) -> None:
    catalog, context, result = example()
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = store.stage("m1", context, result, catalog)
    entry = store.approve(batch, 0, catalog, actor="operator")[0]
    with sqlite3.connect(store.path) as db:
        db.execute("DROP TABLE issue_drafts")
        db.execute("DROP TABLE time_call_budget")
        db.execute("DROP TABLE time_jobs")
        db.execute("DROP VIEW effective_time_entries")
        db.execute("DROP TABLE time_corrections")
        db.execute("PRAGMA user_version=1")
    reopened = TimeStore(store.path)
    assert scalar(reopened, "PRAGMA user_version") == 4
    assert reopened.approve(batch, 0, catalog, actor="operator") == (entry,)
    assert scalar(reopened, "SELECT COUNT(*) FROM time_corrections") == 0


def test_concurrent_corrections_and_rollback(tmp_path: Path) -> None:
    catalog, context, result = example()
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = store.stage("m1", context, result, catalog)
    entry = store.approve(batch, 0, catalog, actor="operator")[0]

    def correct(minutes: int) -> int:
        try:
            updated = store.correct_entry(
                entry.id,
                0,
                catalog,
                actor="operator",
                reason="Synthetic concurrent correction",
                issue_id=entry.issue_id,
                work_date=DAY,
                minutes=minutes,
            )
        except ValueError as exc:
            assert "Stale" in str(exc)
            return 0
        assert updated is not None
        return updated.minutes

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(correct, (40, 50)))
    assert outcomes.count(0) == 1
    assert scalar(store, "SELECT COUNT(*) FROM time_corrections") == 1
    effective = sum(outcomes)
    with sqlite3.connect(store.path) as db:
        db.execute(
            """CREATE TRIGGER stop_correction BEFORE INSERT ON time_corrections
            BEGIN SELECT RAISE(ABORT,'synthetic failure'); END"""
        )
    with pytest.raises(sqlite3.IntegrityError, match="synthetic failure"):
        store.correct_entry(
            entry.id,
            1,
            catalog,
            actor="operator",
            reason="Synthetic rollback",
            issue_id=entry.issue_id,
            work_date=DAY,
            minutes=60,
        )
    assert scalar(store, "SELECT SUM(minutes) FROM effective_time_entries") == effective
    assert scalar(store, "SELECT COUNT(*) FROM time_corrections") == 1
