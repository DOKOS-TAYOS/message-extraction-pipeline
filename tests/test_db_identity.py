"""Fail closed on incompatible SQLite files; migrate real legacy orders."""

import sqlite3
from pathlib import Path

import pytest

from app.module_spec import ORDERS
from app.store import SCHEMA, Store

# Initial open-source schema, independent of the current SCHEMA.
LEGACY_SCHEMA = """
CREATE TABLE jobs (
    id INTEGER PRIMARY KEY,
    customer TEXT NOT NULL,
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt REAL NOT NULL DEFAULT 0,
    base_order INTEGER,
    base_version INTEGER,
    proposed TEXT,
    issues TEXT,
    result TEXT,
    created REAL NOT NULL,
    finished REAL
);
CREATE TABLE messages (
    id TEXT PRIMARY KEY,
    customer TEXT NOT NULL,
    text TEXT NOT NULL,
    ts INTEGER NOT NULL,
    received REAL NOT NULL,
    job_id INTEGER REFERENCES jobs(id)
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE audit (
    id INTEGER PRIMARY KEY,
    job_id INTEGER,
    order_id INTEGER,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    detail TEXT NOT NULL,
    ts REAL NOT NULL
);
CREATE TABLE usage (
    id INTEGER PRIMARY KEY,
    job_id INTEGER,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    ts REAL NOT NULL
);
"""


def execute(path: Path, sql: str) -> None:
    db = sqlite3.connect(path)
    try:
        db.executescript(sql)
    finally:
        db.close()


def test_new_store_is_marked_and_reopens(tmp_path: Path) -> None:
    path = tmp_path / "orders.sqlite3"
    store = Store(path)
    store.ingest([("first", "synthetic", "text", 1)])
    reopened = Store(path)
    with reopened.tx() as db:
        assert db.execute("PRAGMA application_id").fetchone()[0] == (
            ORDERS.database_application_id
        )
        assert db.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 1


def test_legacy_schema_migrates_without_losing_review(tmp_path: Path) -> None:
    path = tmp_path / "orders.sqlite3"
    execute(
        path,
        LEGACY_SCHEMA
        + """
        INSERT INTO jobs(id,customer,state,attempts,created)
        VALUES(1,'synthetic','review',2,1);
        INSERT INTO messages VALUES('m1','synthetic','text',1,1,1);
        INSERT INTO audit VALUES(1,1,NULL,'test','operator','',1);
        INSERT INTO usage VALUES(1,1,'test-model',4,2,1);
        """,
    )
    store = Store(path)
    assert store.list_rows("SELECT id,state,attempts,review_revision FROM jobs") == [
        {"id": 1, "state": "review", "attempts": 2, "review_revision": 0}
    ]
    assert store.list_rows("SELECT id,job_id FROM messages") == [
        {"id": "m1", "job_id": 1}
    ]
    assert store.list_rows("SELECT action FROM audit") == [{"action": "test"}]
    assert store.list_rows("SELECT input_tokens FROM usage") == [{"input_tokens": 4}]
    Store(path)


@pytest.mark.parametrize(
    "schema",
    [
        "CREATE TABLE unrelated(id INTEGER PRIMARY KEY);",
        LEGACY_SCHEMA + "CREATE TABLE time_entries(id INTEGER PRIMARY KEY);",
        LEGACY_SCHEMA.replace("snapshot TEXT NOT NULL", "snapshot BLOB NOT NULL"),
        LEGACY_SCHEMA + "PRAGMA application_id=1234;",
        "PRAGMA application_id=1296388175;",
    ],
)
def test_incompatible_database_is_not_modified(tmp_path: Path, schema: str) -> None:
    path = tmp_path / "orders.sqlite3"
    execute(path, schema)
    original = path.read_bytes()
    with pytest.raises(ValueError, match="Database belongs|Incompatible orders"):
        Store(path)
    assert path.read_bytes() == original
    assert not Path(str(path) + "-wal").exists()


def test_failed_migration_leaves_legacy_schema_unmarked(tmp_path: Path) -> None:
    path = tmp_path / "orders.sqlite3"
    execute(
        path,
        LEGACY_SCHEMA
        + """
        INSERT INTO orders VALUES(1,'same','{}',1,'open',1);
        INSERT INTO orders VALUES(2,'same','{}',1,'open',1);
        """,
    )
    before = path.read_bytes()
    with pytest.raises(sqlite3.IntegrityError):
        Store(path)
    assert path.read_bytes() == before


def test_unmarked_current_schema_is_recognized(tmp_path: Path) -> None:
    path = tmp_path / "orders.sqlite3"
    execute(path, SCHEMA)
    with Store(path).tx() as db:
        assert db.execute("PRAGMA application_id").fetchone()[0] == (
            ORDERS.database_application_id
        )


def test_transaction_rejects_changed_identity(tmp_path: Path) -> None:
    path = tmp_path / "orders.sqlite3"
    store = Store(path)
    execute(path, "PRAGMA application_id=1234;")
    with pytest.raises(ValueError, match="not an initialized orders database"):
        store.ingest([("first", "synthetic", "text", 1)])
