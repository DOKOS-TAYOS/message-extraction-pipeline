"""Independent time-review persistence; all approval is explicitly human."""

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from app.security import private_file
from app.time_catalog import TimeCatalog
from app.time_task import TimeContext, TimeExtraction
from app.time_validation import TimeValidation, validate_time

DATABASE_FILENAME = "time_tracking.sqlite3"
APPLICATION_ID = 0x4D455054
SCHEMA_VERSION = 1
MAX_EXPORT_DAYS = 366
MAX_EXPORT_ENTRIES = 20_000
SCHEMA = """
CREATE TABLE time_messages (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    message_id TEXT NOT NULL,
    sender TEXT NOT NULL,
    user_id TEXT NOT NULL,
    message_date TEXT NOT NULL,
    text TEXT NOT NULL,
    refs TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('review','approved','rejected')),
    revision INTEGER NOT NULL CHECK(revision>=0),
    UNIQUE(source,message_id)
);
CREATE TABLE time_revisions (
    batch_id INTEGER NOT NULL REFERENCES time_messages(id),
    revision INTEGER NOT NULL,
    extraction TEXT NOT NULL,
    PRIMARY KEY(batch_id,revision)
);
CREATE TABLE time_entries (
    id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES time_messages(id),
    ordinal INTEGER NOT NULL,
    user_id TEXT NOT NULL,
    issue_id TEXT NOT NULL,
    work_date TEXT NOT NULL,
    minutes INTEGER NOT NULL CHECK(minutes BETWEEN 1 AND 1440),
    UNIQUE(batch_id,ordinal)
);
CREATE INDEX time_user_day ON time_entries(user_id,work_date);
CREATE TABLE time_audit (
    id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES time_messages(id),
    revision INTEGER NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    warnings TEXT NOT NULL,
    ts REAL NOT NULL
);
"""

ACKNOWLEDGEABLE = frozenset({"implicit_date", "outside_period"})


@dataclass(frozen=True)
class Review:
    id: int
    revision: int
    state: str
    context: TimeContext = field(repr=False)
    extraction: TimeExtraction = field(repr=False)
    validation: TimeValidation = field(repr=False)


@dataclass(frozen=True)
class ApprovedEntry:
    id: int
    batch_id: int
    user_id: str
    issue_id: str
    work_date: date
    minutes: int


def _schema(db: sqlite3.Connection) -> list:
    return db.execute(
        "SELECT type,name,sql FROM sqlite_schema "
        "WHERE name NOT GLOB 'sqlite_*' ORDER BY type,name"
    ).fetchall()


def _create_schema(db: sqlite3.Connection) -> None:
    for statement in SCHEMA.split(";"):
        if statement.strip():
            db.execute(statement)


def _require_identity(db: sqlite3.Connection) -> None:
    if (
        db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID
        or db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION
    ):
        raise ValueError("Incompatible time tracking database.")


def _audit(
    db: sqlite3.Connection,
    batch_id: int,
    revision: int,
    action: str,
    actor: str,
    warnings: tuple[str, ...] = (),
) -> None:
    db.execute(
        "INSERT INTO time_audit(batch_id,revision,action,actor,warnings,ts) "
        "VALUES(?,?,?,?,?,?)",
        (batch_id, revision, action, actor, json.dumps(warnings), time.time()),
    )


def _operator(actor: str, revision: int) -> None:
    # The caller must authenticate the operator; actor is not a credential.
    if not isinstance(actor, str) or not actor.strip() or len(actor) > 128:
        raise ValueError("Invalid review actor.")
    if type(revision) is not int or revision < 0:
        raise ValueError("Invalid review revision.")


def _load(db: sqlite3.Connection, batch_id: int) -> sqlite3.Row:
    row = db.execute(
        """SELECT m.*, r.extraction FROM time_messages m
        JOIN time_revisions r ON r.batch_id=m.id AND r.revision=m.revision
        WHERE m.id=?""",
        (batch_id,),
    ).fetchone()
    if row is None:
        raise ValueError("Unknown time review.")
    return row


def _context(row: sqlite3.Row) -> TimeContext:
    return TimeContext(
        row["source"],
        row["sender"],
        row["text"],
        date.fromisoformat(row["message_date"]),
        tuple(tuple(pair) for pair in json.loads(row["refs"])),
        row["user_id"],
    )


def _pending(row: sqlite3.Row, revision: int) -> None:
    if row["revision"] != revision:
        raise ValueError("Stale time review revision.")
    if row["state"] != "review":
        raise ValueError("Time review is already closed.")


def _entries(db: sqlite3.Connection, batch_id: int) -> tuple[ApprovedEntry, ...]:
    return tuple(
        ApprovedEntry(
            row["id"],
            row["batch_id"],
            row["user_id"],
            row["issue_id"],
            date.fromisoformat(row["work_date"]),
            row["minutes"],
        )
        for row in db.execute(
            "SELECT * FROM time_entries WHERE batch_id=? ORDER BY ordinal", (batch_id,)
        )
    )


class TimeStore:
    """Trusted local API only; not wired into the production application."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        private_file(path)
        for suffix in ("-wal", "-shm", "-journal"):
            private_file(Path(str(path) + suffix), create=False)
        db = sqlite3.connect(path, timeout=15, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            actual = _schema(db)
            application_id = db.execute("PRAGMA application_id").fetchone()[0]
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if not actual and application_id == 0 and version == 0:
                _create_schema(db)
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            else:
                _require_identity(db)
                expected = sqlite3.connect(":memory:")
                try:
                    _create_schema(expected)
                    if actual != _schema(expected):
                        raise ValueError("Incompatible time tracking schema.")
                finally:
                    expected.close()
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @contextmanager
    def _tx(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            _require_identity(db)
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def stage(
        self,
        message_id: str,
        context: TimeContext,
        result: TimeExtraction,
        catalog: TimeCatalog,
    ) -> int:
        """Deduplicate by authenticated source/message ID, never by model output."""
        if (
            not isinstance(message_id, str)
            or not message_id.strip()
            or len(message_id) > 512
        ):
            raise ValueError("Invalid message identifier.")
        with self._tx(True) as db:
            validate_time(result, context, catalog)
            row = db.execute(
                "SELECT * FROM time_messages WHERE source=? AND message_id=?",
                (context.source, message_id),
            ).fetchone()
            if row is not None:
                if (
                    row["sender"],
                    row["user_id"],
                    row["message_date"],
                    row["text"],
                ) != (
                    context.sender,
                    context.user_id,
                    context.message_date.isoformat(),
                    context.text,
                ):
                    raise ValueError("Conflicting time message identity.")
                return row["id"]
            cursor = db.execute(
                """INSERT INTO time_messages
                (source,message_id,sender,user_id,message_date,text,refs,state,revision)
                VALUES(?,?,?,?,?,?,?,'review',0)""",
                (
                    context.source,
                    message_id,
                    context.sender,
                    context.user_id,
                    context.message_date.isoformat(),
                    context.text,
                    json.dumps(context.references),
                ),
            )
            batch_id = cursor.lastrowid
            db.execute(
                "INSERT INTO time_revisions VALUES(?,?,?)",
                (batch_id, 0, result.model_dump_json()),
            )
            _audit(db, batch_id, 0, "stage", "pipeline")
            return batch_id

    def review(self, batch_id: int, catalog: TimeCatalog) -> Review:
        with self._tx() as db:
            row = _load(db, batch_id)
            context = _context(row)
            result = TimeExtraction.model_validate_json(row["extraction"])
            return Review(
                batch_id,
                row["revision"],
                row["state"],
                context,
                result,
                validate_time(result, context, catalog),
            )

    def revise(
        self,
        batch_id: int,
        revision: int,
        result: TimeExtraction,
        catalog: TimeCatalog,
        *,
        actor: str,
    ) -> int:
        _operator(actor, revision)
        with self._tx(True) as db:
            row = _load(db, batch_id)
            _pending(row, revision)
            validate_time(result, _context(row), catalog)
            next_revision = revision + 1
            db.execute(
                "INSERT INTO time_revisions VALUES(?,?,?)",
                (batch_id, next_revision, result.model_dump_json()),
            )
            db.execute(
                "UPDATE time_messages SET revision=? WHERE id=?",
                (next_revision, batch_id),
            )
            _audit(db, batch_id, next_revision, "revise", actor)
            return next_revision

    def reject(self, batch_id: int, revision: int, *, actor: str) -> None:
        _operator(actor, revision)
        with self._tx(True) as db:
            _pending(_load(db, batch_id), revision)
            db.execute(
                "UPDATE time_messages SET state='rejected' WHERE id=?", (batch_id,)
            )
            _audit(db, batch_id, revision, "reject", actor)

    def approve(
        self,
        batch_id: int,
        revision: int,
        catalog: TimeCatalog,
        *,
        actor: str,
        accepted_warnings: tuple[str, ...] = (),
    ) -> tuple[ApprovedEntry, ...]:
        """Atomically approve one exact revision against the current catalog."""
        _operator(actor, revision)
        with self._tx(True) as db:
            row = _load(db, batch_id)
            if row["revision"] != revision:
                raise ValueError("Stale time review revision.")
            context = _context(row)
            if (
                catalog.user_for_sender(context.source, context.sender)
                != context.user_id
            ):
                raise PermissionError("Time tracking identity has changed.")
            if row["state"] == "approved":
                entries = _entries(db, batch_id)
                for entry in entries:
                    catalog.require_issue(
                        context.source, context.sender, entry.issue_id
                    )
                return entries
            _pending(row, revision)
            result = TimeExtraction.model_validate_json(row["extraction"])
            validation = validate_time(result, context, catalog)
            warnings = set(validation.issues)
            if not validation.drafts or warnings - ACKNOWLEDGEABLE:
                raise ValueError("Unresolved time review issues.")
            if warnings != set(accepted_warnings):
                raise ValueError(
                    "Explicit acknowledgement of review warnings required."
                )
            for ordinal, draft in enumerate(validation.drafts):
                day = draft.work_date.isoformat()
                total = db.execute(
                    "SELECT COALESCE(SUM(minutes),0) FROM time_entries "
                    "WHERE user_id=? AND work_date=?",
                    (context.user_id, day),
                ).fetchone()[0]
                if total + draft.minutes > 1440:
                    raise ValueError("Approved daily minutes would exceed 1440.")
                db.execute(
                    """INSERT INTO time_entries
                    (batch_id,ordinal,user_id,issue_id,work_date,minutes)
                    VALUES(?,?,?,?,?,?)""",
                    (
                        batch_id,
                        ordinal,
                        context.user_id,
                        draft.issue_id,
                        day,
                        draft.minutes,
                    ),
                )
            db.execute(
                "UPDATE time_messages SET state='approved' WHERE id=?", (batch_id,)
            )
            _audit(db, batch_id, revision, "approve", actor, tuple(sorted(warnings)))
            return _entries(db, batch_id)

    def approved_entries(
        self,
        catalog: TimeCatalog,
        source: str,
        sender: str,
        start: date,
        end: date,
    ) -> tuple[ApprovedEntry, ...]:
        """Read only the authenticated user's approved rows in one snapshot."""
        user = catalog.user_for_sender(source, sender)
        allowed = {issue.id for issue in catalog.authorized_issues(source, sender)}
        if (
            type(start) is not date
            or type(end) is not date
            or not 0 <= (end - start).days < MAX_EXPORT_DAYS
        ):
            raise ValueError("Invalid export date range.")
        with self._tx() as db:
            rows = db.execute(
                """SELECT e.* FROM time_entries e
                JOIN time_messages m ON m.id=e.batch_id AND m.user_id=e.user_id
                WHERE m.state='approved' AND e.user_id=?
                AND e.work_date BETWEEN ? AND ?
                ORDER BY e.work_date,e.issue_id,e.id LIMIT ?""",
                (user, start.isoformat(), end.isoformat(), MAX_EXPORT_ENTRIES + 1),
            ).fetchall()
            if len(rows) > MAX_EXPORT_ENTRIES:
                raise ValueError("Too many approved entries for one export.")
            if any(row["issue_id"] not in allowed for row in rows):
                raise PermissionError("Export contains no-longer-authorized entries.")
            return tuple(
                ApprovedEntry(
                    row["id"],
                    row["batch_id"],
                    row["user_id"],
                    row["issue_id"],
                    date.fromisoformat(row["work_date"]),
                    row["minutes"],
                )
                for row in rows
            )
