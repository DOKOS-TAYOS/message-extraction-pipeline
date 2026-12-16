"""Inference storage tests without orders, providers or paid API calls."""

import sqlite3
from collections.abc import Iterator
from datetime import datetime, timezone

import pytest

from app import inference_store
from app.recovery import InferenceFailure


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE inference_calls(day TEXT PRIMARY KEY, calls INTEGER NOT NULL);
        CREATE TABLE usage(job_id INTEGER, model TEXT, input_tokens INTEGER,
                           output_tokens INTEGER, ts REAL);
        CREATE TABLE inference_pause(id INTEGER PRIMARY KEY, category TEXT,
            code TEXT, since REAL, last_failure_at REAL, next_retry_at REAL,
            failures INTEGER);
        CREATE TABLE jobs(id INTEGER PRIMARY KEY, state TEXT, attempts INTEGER,
            next_attempt REAL, retry_baseline INTEGER);
        CREATE TABLE messages(id INTEGER PRIMARY KEY, job_id INTEGER);
        """
    )
    try:
        yield conn
    finally:
        conn.close()


def test_daily_and_monthly_call_limits(db: sqlite3.Connection) -> None:
    dec = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    jan = datetime(2027, 1, 1, tzinfo=timezone.utc)
    tomorrow = datetime(2027, 1, 2, tzinfo=timezone.utc)
    with db:
        assert inference_store.reserve_call(db, dec, 1, 1, 0, 0)
        assert not inference_store.reserve_call(db, dec, 1, 0, 0, 0)
        assert inference_store.reserve_call(db, jan, 1, 1, 0, 0)
        assert not inference_store.reserve_call(db, tomorrow, 1, 1, 0, 0)
        assert inference_store.reserve_call(db, tomorrow, 0, 0, 0, 0)
    assert db.execute("SELECT SUM(calls) FROM inference_calls").fetchone()[0] == 3


def test_usage_and_token_budget(
    db: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime(2027, 1, 2, tzinfo=timezone.utc)
    monkeypatch.setattr(inference_store.time, "time", lambda: now.timestamp())
    with db:
        counts = inference_store.usage_counts({"input_tokens": 40, "output_tokens": 2})
        inference_store.record_usage(db, 1, "test-model", counts)
        assert not inference_store.reserve_call(db, now, 0, 0, 42, 0)
        assert not inference_store.reserve_call(db, now, 0, 0, 0, 42)
        assert inference_store.reserve_call(db, now, 0, 0, 43, 43)
    row = db.execute("SELECT input_tokens,output_tokens FROM usage").fetchone()
    assert tuple(row) == (40, 2)


@pytest.mark.parametrize("value", [-1, True, 2**31, 1.5, "12", None])
def test_invalid_usage(value: object) -> None:
    with pytest.raises(ValueError, match="Invalid inference usage counters"):
        inference_store.usage_counts({"input_tokens": value})
    assert inference_store.usage_counts({}) == (0, 0)


def test_pause_retry_and_stale_claim(db: sqlite3.Connection) -> None:
    failure = InferenceFailure("unavailable", "timeout")
    job = {"id": 1, "attempts": 1}

    def defer(now: float) -> dict:
        return inference_store.defer_inference(
            db,
            job,
            failure,
            now=now,
            transient_seconds=10,
            maximum_seconds=120,
            action_seconds=60,
        )

    with db:
        db.execute("INSERT INTO jobs VALUES(1,'processing',1,0,0)")
        assert defer(100) == {"next_retry_at": 110, "failures": 1}
    with pytest.raises(ValueError, match="changed before deferral"), db:
        defer(101)
    assert tuple(db.execute("SELECT state,retry_baseline FROM jobs").fetchone()) == (
        "queued",
        1,
    )
    with db:
        db.execute("UPDATE jobs SET state='processing',attempts=2")
        job["attempts"] = 2
        assert defer(110) == {"next_retry_at": 130, "failures": 2}
        db.execute("INSERT INTO messages VALUES(1,1)")
        db.execute("INSERT INTO messages VALUES(2,NULL)")
    status = inference_store.pause_status(db)
    assert status is not None
    assert status["since"] == 100
    assert status["waiting_messages"] == 2
    assert status["failures"] == 2
    with db:
        assert inference_store.clear_pause(db)
        assert not inference_store.clear_pause(db)
    assert inference_store.pause_status(db) is None


def test_reservation_clears_only_budget_pause(db: sqlite3.Connection) -> None:
    now = datetime(2027, 1, 2, tzinfo=timezone.utc)
    with db:
        db.execute("INSERT INTO inference_pause VALUES(1,'budget','limit',0,0,0,1)")
        assert inference_store.reserve_call(db, now, 0, 0, 0, 0)
        assert inference_store.pause_status(db) is None
        db.execute("INSERT INTO inference_pause VALUES(1,'billing','http_402',0,0,0,1)")
        assert inference_store.reserve_call(db, now, 0, 0, 0, 0)
    status = inference_store.pause_status(db)
    assert status is not None
    assert status["category"] == "billing"


def test_failed_pause_write_rolls_back_job(db: sqlite3.Connection) -> None:
    with db:
        db.execute("INSERT INTO jobs VALUES(1,'processing',1,0,0)")
        db.execute(
            """CREATE TRIGGER reject_pause BEFORE INSERT ON inference_pause
            BEGIN SELECT RAISE(ABORT, 'pause write failed'); END"""
        )
    with pytest.raises(sqlite3.IntegrityError, match="pause write failed"), db:
        inference_store.defer_inference(
            db,
            {"id": 1, "attempts": 1},
            InferenceFailure("unavailable", "timeout"),
            now=100,
            transient_seconds=10,
            maximum_seconds=120,
            action_seconds=60,
        )
    row = db.execute("SELECT state,retry_baseline FROM jobs").fetchone()
    assert tuple(row) == ("processing", 0)
    assert inference_store.pause_status(db) is None
