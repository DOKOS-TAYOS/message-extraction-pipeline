"""Receipt-time grouping and transactional provisional-context checks."""

import sqlite3
from pathlib import Path

import pytest

from app.domain import Line, Order
from app.sources import AudioMessage
from app.store import Store


def order(quantity: str) -> Order:
    return Order(
        lines=[Line(sku="P002", quantity=quantity, unit="kg")], delivery_date=None
    )


def message(store: Store, mid: str, received: float, customer: str = "a") -> None:
    store.ingest([(mid, customer, mid, 1000)])
    with store.tx(True) as db:
        db.execute("UPDATE messages SET received=? WHERE id=?", (received, mid))


def test_gap_even_with_backlog(tmp_path: Path) -> None:
    store = Store(tmp_path / "db.sqlite")
    for mid, received in (("one", 100), ("two", 103), ("three", 108), ("four", 110)):
        message(store, mid, received)
    first = store.claim(5, 60, 30)
    assert len(store.context(first)[1]) == 2
    store.finish(first, order("2"), [], "", False, False)
    second = store.claim(5, 60, 30)
    assert len(store.context(second)[1]) == 2
    assert second["context_job"] == first["id"]
    assert store.context(second)[0] == order("2")
    store.finish(second, order("5"), [], "", False, True)
    assert store.review_gate(second)["state"] == "blocked"
    with pytest.raises(ValueError):
        store.resolve(second["id"], order("5"), "operator")
    store.resolve(first["id"], order("2"), "operator")
    assert store.review_gate(second)["state"] == "ready"
    store.resolve(second["id"], order("5"), "operator")
    assert store.export_rows(None)[0]["version"] == 2


@pytest.mark.parametrize("ignore", [False, True])
def test_changed_predecessor_requires_reprocessing(
    tmp_path: Path, ignore: bool
) -> None:
    store = Store(tmp_path / "db.sqlite")
    message(store, "one", 100)
    first = store.claim(5, 60, 30)
    store.finish(first, order("2"), [], "", False, False)
    message(store, "two", 110)
    second = store.claim(5, 60, 30)
    store.finish(second, order("5"), [], "", False, False)
    store.resolve(first["id"], None if ignore else order("3"), "operator")
    assert store.review_gate(second)["state"] == "stale"
    with pytest.raises(ValueError):
        store.resolve(second["id"], order("5"), "operator")
    store.reprocess(second["id"], 0, "operator")
    resumed = Store(store.path)
    job = resumed.claim(5, 60, 30)
    assert job["id"] == second["id"] and job["review_revision"] == 1
    assert resumed.context(job)[0] == (None if ignore else order("3"))
    resumed.finish(job, order("6"), [], "", False, False)
    with pytest.raises(ValueError):
        resumed.resolve(job["id"], order("5"), "operator", revision=0)
    resumed.resolve(job["id"], order("6"), "operator", revision=1)
    assert len(resumed.export_rows(None)) == 1


def test_old_schema_migration(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    with sqlite3.connect(path) as db:
        db.execute(
            """CREATE TABLE jobs(id INTEGER PRIMARY KEY, customer TEXT NOT NULL,
            state TEXT NOT NULL, attempts INTEGER DEFAULT 0, next_attempt REAL DEFAULT 0,
            base_order INTEGER, base_version INTEGER, proposed TEXT, issues TEXT,
            result TEXT, created REAL NOT NULL, finished REAL)"""
        )
        db.execute("INSERT INTO jobs(customer,state,created) VALUES('a','review',100)")
    store = Store(path)
    job = store.list_rows("SELECT * FROM jobs")[0]
    assert job["review_revision"] == 0 and job["base_snapshot"] is None
    assert store.review_gate(job)["state"] == "ready"


def test_sources_and_maximum_wait(tmp_path: Path) -> None:
    store = Store(tmp_path / "db.sqlite")
    for index, received in enumerate(range(100, 112, 2)):
        message(store, str(index), received, "source-a")
    message(store, "other", 101, "source-b")
    first = store.claim(5, 10, 30)
    assert len(store.context(first)[1]) == 5
    store.finish(first, order("2"), [], "", False, False)
    second = store.claim(5, 10, 30)
    assert second["customer"] == "source-b"
    store.finish(second, order("1"), [], "", False, False)
    third = store.claim(5, 10, 30)
    assert third["customer"] == "source-a"
    assert len(store.context(third)[1]) == 1


def test_reprocess_never_auto_applies(tmp_path: Path) -> None:
    store = Store(tmp_path / "db.sqlite")
    message(store, "one", 100)
    first = store.claim(5, 60, 30)
    store.finish(first, order("2"), [], "", False, False)
    store.reprocess(first["id"], 0, "operator")
    job = store.claim(5, 60, 30)
    store.finish(job, order("2"), [], "", False, True)
    assert store.list_rows("SELECT state FROM jobs")[0]["state"] == "review"


def test_manual_reprocess_renews_retry_budget_without_reusing_attempt_ids(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "db.sqlite")
    message(store, "one", 100)
    first = store.claim(0, 0, 30)
    assert first is not None
    store.fail(first, "failure", 1)
    store.reprocess(first["id"], 0, "operator")
    retry = store.claim(0, 0, 30)
    assert retry is not None and retry["attempts"] == first["attempts"] + 1
    store.fail(retry, "temporary", 2)
    assert store.list_rows("SELECT state FROM jobs")[0]["state"] == "queued"
    with store.tx(True) as db:
        db.execute("UPDATE jobs SET next_attempt=0")
    final = store.claim(0, 0, 30)
    assert final is not None and final["attempts"] == retry["attempts"] + 1
    store.fail(final, "temporary", 2)
    assert store.list_rows("SELECT state FROM jobs")[0]["state"] == "review"


def test_old_worker_cannot_claim_or_discard_pending_audio(tmp_path: Path) -> None:
    store = Store(tmp_path / "db.sqlite")
    store.ingest_whatsapp([AudioMessage("voice", "a", 100, "123", "456")])
    job = store.claim(0, 0, 30)
    assert job is not None
    store.recover()
    # This is the claim UPDATE used by releases before audio support.
    with pytest.raises(sqlite3.IntegrityError, match="Audio-aware"):
        with store.tx(True) as db:
            db.execute(
                "UPDATE jobs SET state='processing', attempts=attempts+1 WHERE id=?",
                (job["id"],),
            )
    assert store.list_rows("SELECT state FROM jobs")[0]["state"] == "queued"
    resumed = store.claim(0, 0, 30)
    assert resumed is not None
    store.finish(resumed, None, [], "", False, False)
    with pytest.raises(sqlite3.IntegrityError, match="pending audio"):
        with store.tx(True) as db:
            db.execute("UPDATE jobs SET state='ignored' WHERE id=?", (job["id"],))
    store.resolve(job["id"], None, "operator")
    assert store.audio_for_job(job["id"])[0]["media_id"] is None
