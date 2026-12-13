"""Queue selection tests without any order tables or model calls."""

import sqlite3
from collections.abc import Iterator

import pytest

from app.inbox import select_next_batch


@pytest.fixture
def inbox_db() -> Iterator[sqlite3.Connection]:
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(
        """
        CREATE TABLE messages(id TEXT, customer TEXT, received REAL, job_id INTEGER);
        CREATE TABLE jobs(id INTEGER, customer TEXT, state TEXT);
        """
    )
    try:
        yield db
    finally:
        db.close()


def test_debounce_and_limit(inbox_db: sqlite3.Connection) -> None:
    inbox_db.executemany(
        "INSERT INTO messages VALUES(?,?,?,NULL)",
        [("a", "u", 10), ("b", "u", 12), ("c", "u", 13)],
    )
    assert select_next_batch(inbox_db, 14, 5, 60, 10) is None
    assert select_next_batch(inbox_db, 18, 5, 60, 10) == ("u", ["a", "b", "c"])
    assert select_next_batch(inbox_db, 14, 5, 60, 2) == ("u", ["a", "b"])


def test_batch_boundary_and_max_wait(inbox_db: sqlite3.Connection) -> None:
    inbox_db.executemany(
        "INSERT INTO messages VALUES(?,?,?,NULL)",
        [("a", "u", 10), ("b", "u", 14), ("c", "u", 18), ("d", "u", 22)],
    )
    assert select_next_batch(inbox_db, 22, 5, 10, 10) == ("u", ["a", "b", "c"])
    assert select_next_batch(inbox_db, 20, 5, 60, 10) is None
    inbox_db.execute("UPDATE messages SET received=30 WHERE id='d'")
    assert select_next_batch(inbox_db, 30, 5, 60, 10) == ("u", ["a", "b", "c"])


def test_pending_retry_isolated_but_review_does_not_block(
    inbox_db: sqlite3.Connection,
) -> None:
    inbox_db.executemany(
        "INSERT INTO jobs VALUES(?,?,?)",
        [(1, "retry", "queued"), (2, "review", "review"), (3, "busy", "processing")],
    )
    inbox_db.executemany(
        "INSERT INTO messages VALUES(?,?,?,NULL)",
        [("a", "retry", 1), ("b", "busy", 2), ("c", "review", 3), ("d", "new", 4)],
    )
    assert select_next_batch(inbox_db, 10, 5, 60, 10) == ("review", ["c"])
    inbox_db.execute("UPDATE messages SET job_id=2 WHERE id='c'")
    assert select_next_batch(inbox_db, 10, 5, 60, 10) == ("new", ["d"])
