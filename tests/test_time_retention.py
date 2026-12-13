"""Closed evidence retention and independent time-store recovery."""

import sqlite3
import time
from contextlib import closing
from pathlib import Path

import pytest

from app.time_backup import backup_time_store, restore_time_store
from app.time_catalog import load_time_catalog
from app.time_export import export_period
from app.time_store import TimeStore
from app.time_task import TimeExtraction, build_time_request

FIXTURES = Path(__file__).parent / "fixtures" / "time_tracking"


def test_retention_and_recovery(tmp_path: Path) -> None:
    from datetime import date

    day = date(2026, 12, 13)
    catalog = load_time_catalog(FIXTURES)
    context, _ = build_time_request(
        catalog, "bridge", "synthetic-a", "Hoy 25 minutos informe", day
    )
    result = TimeExtraction.model_validate(
        {
            "intent": "log",
            "activities": [
                {
                    "candidate": "C01",
                    "minutes": 25,
                    "work_date": day.isoformat(),
                    "date_evidence": "Hoy",
                    "duration_evidence": "25 minutos",
                    "evidence": "25 minutos informe",
                }
            ],
        }
    )
    store = TimeStore(tmp_path / "time.sqlite3")
    approved = store.stage("m1", context, result, catalog)
    rejected = store.stage("m2", context, result, catalog)
    pending = store.stage("m3", context, result, catalog)
    store.revise(approved, 0, result, catalog, actor="operator")
    entry = store.approve(approved, 1, catalog, actor="operator")[0]
    store.reject(rejected, 0, actor="operator")
    before = export_period(store, catalog, "bridge", "synthetic-a", "S1")
    cutoff = time.time()
    assert store.purge_closed_evidence(cutoff, actor="operator", limit=1) == 1
    assert store.purge_closed_evidence(cutoff, actor="operator") == 1
    assert store.purge_closed_evidence(cutoff, actor="operator") == 0
    assert store.review(pending, catalog).state == "review"
    for batch in (approved, rejected):
        with pytest.raises(ValueError, match="expired"):
            store.review(batch, catalog)
    with pytest.raises(ValueError, match="expired"):
        store.stage("m1", context, result, catalog)
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute(
            "SELECT text,refs FROM time_messages WHERE id=?", (approved,)
        ).fetchone() == ("", "[]")
        assert db.execute(
            "SELECT extraction FROM time_revisions WHERE batch_id=?", (approved,)
        ).fetchall() == [("null",), ("null",)]
    assert store.approve(approved, 1, catalog, actor="operator") == (entry,)
    assert export_period(store, catalog, "bridge", "synthetic-a", "S1") == before
    backup = backup_time_store(store, tmp_path / "backup.sqlite3")
    restored_path = restore_time_store(backup, tmp_path / "restored.sqlite3")
    restored = TimeStore(restored_path)
    assert export_period(restored, catalog, "bridge", "synthetic-a", "S1") == before
    with pytest.raises(ValueError, match="expired"):
        restored.stage("m1", context, result, catalog)
    assert restored.review(pending, catalog).state == "review"


@pytest.mark.parametrize("cutoff", [-1, float("nan"), float("inf"), True, 1e15])
def test_invalid_retention_cutoff(tmp_path: Path, cutoff: float) -> None:
    store = TimeStore(tmp_path / "time.sqlite3")
    with pytest.raises(ValueError, match="retention cutoff"):
        store.purge_closed_evidence(cutoff, actor="operator")


def test_backup_refuses_overwrite_and_foreign_db(tmp_path: Path) -> None:
    store = TimeStore(tmp_path / "time.sqlite3")
    backup = backup_time_store(store, tmp_path / "backup.sqlite3")
    original = backup.read_bytes()
    with pytest.raises(FileExistsError):
        backup_time_store(store, backup)
    assert backup.read_bytes() == original
    foreign = tmp_path / "foreign.sqlite3"
    with closing(sqlite3.connect(foreign)) as db:
        db.execute("CREATE TABLE orders(id INTEGER PRIMARY KEY)")
        db.commit()
    destination = tmp_path / "restore.sqlite3"
    with pytest.raises(ValueError, match="Incompatible"):
        restore_time_store(foreign, destination)
    assert not destination.exists()
    sidecar = Path(str(destination) + "-wal")
    sidecar.touch()
    with pytest.raises(FileExistsError):
        restore_time_store(backup, destination)
    assert not destination.exists()
    assert sidecar.exists()


def test_restore_refuses_unexpected_schema(tmp_path: Path) -> None:
    store = TimeStore(tmp_path / "time.sqlite3")
    backup = backup_time_store(store, tmp_path / "backup.sqlite3")
    with closing(sqlite3.connect(backup)) as db:
        db.execute("CREATE TABLE unexpected(id INTEGER PRIMARY KEY)")
        db.commit()
    destination = tmp_path / "restore.sqlite3"
    with pytest.raises(ValueError, match="schema"):
        restore_time_store(backup, destination)
    assert not destination.exists()
