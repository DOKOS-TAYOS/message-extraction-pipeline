"""Exercise the shared queue without an orders table."""

import sqlite3
from collections.abc import Iterator

import pytest

from app.inbox import claim_next


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE jobs(id INTEGER PRIMARY KEY, customer TEXT, state TEXT,
            created REAL, next_attempt REAL DEFAULT 0, attempts INTEGER DEFAULT 0,
            audio_claim_attempt INTEGER DEFAULT 0, context TEXT);
        CREATE TABLE messages(id TEXT PRIMARY KEY, customer TEXT, received REAL,
            job_id INTEGER);
        CREATE TABLE inference_pause(next_retry_at REAL);
        INSERT INTO messages VALUES('m1','synthetic',1,NULL);
        """
    )
    try:
        yield conn
    finally:
        conn.close()


def capture(db: sqlite3.Connection, jid: int, customer: str) -> None:
    db.execute("UPDATE jobs SET context=? WHERE id=?", (customer, jid))


def needs_recapture(job: sqlite3.Row) -> bool:
    return job["context"] is None


def claim(db: sqlite3.Connection, now: float = 10) -> dict | None:
    return claim_next(
        db,
        now,
        0,
        0,
        10,
        capture_context=capture,
        needs_recapture=needs_recapture,
    )


def test_claim_and_retry_keep_context(db: sqlite3.Connection) -> None:
    with db:
        first = claim(db)
        assert first is not None
        assert first["context"] == "synthetic"
        assert first["attempts"] == first["audio_claim_attempt"] == 1
        db.execute("UPDATE jobs SET state='queued',context='captured'")
        retry = claim(db)
        assert retry is not None
        assert retry["id"] == first["id"]
        assert retry["context"] == "captured"
        assert retry["attempts"] == retry["audio_claim_attempt"] == 2
        db.execute("UPDATE jobs SET state='queued',context=NULL")
        refreshed = claim(db)
        assert refreshed is not None
        assert refreshed["context"] == "synthetic"
        assert refreshed["attempts"] == 3
    assert db.execute("SELECT job_id FROM messages").fetchone()[0] == first["id"]


def test_pause_prevents_claim(db: sqlite3.Connection) -> None:
    with db:
        db.execute("INSERT INTO inference_pause VALUES(20)")
        assert claim(db) is None
        assert db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
        assert claim(db, 20) is not None


def test_failed_capture_rolls_back_claim(db: sqlite3.Connection) -> None:
    def fail_capture(db: sqlite3.Connection, jid: int, customer: str) -> None:
        capture(db, jid, customer)
        raise ValueError("capture failed")

    with pytest.raises(ValueError, match="capture failed"), db:
        claim_next(
            db,
            10,
            0,
            0,
            10,
            capture_context=fail_capture,
            needs_recapture=needs_recapture,
        )
    assert db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    assert db.execute("SELECT job_id FROM messages").fetchone()[0] is None
    with db:
        assert claim(db) is not None
