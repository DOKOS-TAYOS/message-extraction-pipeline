"""Recognize orders databases before any durable schema changes.

The application ID distinguishes modules; it is not an authentication mechanism.
Only trusted, app-owned database files are supported.
"""

import sqlite3

from app.module_spec import ORDERS

# These tables are present in the initial open-source orders schema.
LEGACY_TABLES = frozenset({"jobs", "messages", "orders", "audit", "usage"})
LEGACY_JOB_ADDITIONS = frozenset(
    {
        "base_snapshot",
        "context_job",
        "review_revision",
        "review_options",
        "audio_deferrals",
        "retry_baseline",
        "audio_claim_attempt",
    }
)


def _signatures(db: sqlite3.Connection) -> dict:
    objects = db.execute(
        """SELECT name,type FROM sqlite_schema WHERE type IN ('table','view')
        AND name NOT GLOB 'sqlite_*'"""
    ).fetchall()
    if any(row[1] != "table" for row in objects):
        raise ValueError("Incompatible orders database schema.")
    return {
        row[0]: {
            col[0]: tuple(col[1:])
            for col in db.execute(
                """SELECT name,type,"notnull",dflt_value,pk,hidden
                FROM pragma_table_xinfo(?)""",
                (row[0],),
            )
        }
        for row in objects
    }


def validate_orders_database(db: sqlite3.Connection, schema: str) -> None:
    """Accept an empty file, a known legacy schema, or this module's full schema."""
    application_id = db.execute("PRAGMA application_id").fetchone()[0]
    if application_id not in (0, ORDERS.database_application_id):
        raise ValueError("Database belongs to a different application or module.")
    actual = _signatures(db)
    if not actual and application_id == 0:
        return
    # Compare against the canonical schema rather than duplicating column types.
    expected_db = sqlite3.connect(":memory:")
    try:
        expected_db.executescript(schema)
        expected = _signatures(expected_db)
    finally:
        expected_db.close()
    if application_id == ORDERS.database_application_id:
        compatible = actual == expected
    else:
        compatible = LEGACY_TABLES <= actual.keys() <= expected.keys()
        if compatible:
            for name, columns in actual.items():
                reference = expected[name]
                required = reference.keys()
                if name == "jobs":
                    required = required - LEGACY_JOB_ADDITIONS
                if not (
                    required <= columns.keys() <= reference.keys()
                    and all(reference[key] == value for key, value in columns.items())
                ):
                    compatible = False
                    break
    if not compatible:
        raise ValueError("Incompatible orders database schema.")


def mark_orders_database(db: sqlite3.Connection) -> None:
    # Only called in the same write transaction as successful initialization.
    db.execute(f"PRAGMA application_id={ORDERS.database_application_id}")


def require_orders_identity(db: sqlite3.Connection) -> None:
    if db.execute("PRAGMA application_id").fetchone()[0] != (
        ORDERS.database_application_id
    ):
        raise ValueError("Database is not an initialized orders database.")
