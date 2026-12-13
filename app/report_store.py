"""Independent offline report persistence and deterministic approved exports."""

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from app.report_task import (
    ReportContext,
    ReportExtraction,
    require_reference,
    validate_report,
)
from app.security import InferenceBudgetExceeded, private_file
from app.time_catalog import TimeCatalog

DATABASE_FILENAME = "work_reports.sqlite3"
APPLICATION_ID = 0x4D455052
SCHEMA_VERSION = 2
SCHEMA = """
CREATE TABLE report_drafts (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    message_id TEXT NOT NULL,
    sender TEXT NOT NULL,
    user_id TEXT NOT NULL,
    issue_id TEXT NOT NULL,
    received_date TEXT NOT NULL,
    text TEXT NOT NULL,
    payload TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('review','approved','rejected')),
    revision INTEGER NOT NULL CHECK(revision>=0),
    actor TEXT NOT NULL,
    reference_title TEXT,
    UNIQUE(source,message_id),
    CHECK((state='approved')=(reference_title IS NOT NULL))
);
CREATE TABLE report_audit (
    draft_id INTEGER NOT NULL REFERENCES report_drafts(id),
    revision INTEGER NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    PRIMARY KEY(draft_id,revision,action)
);
"""

SCHEMA_V1 = SCHEMA
BUDGET_SCHEMA = """
CREATE TABLE report_call_budget (
    utc_day INTEGER PRIMARY KEY,
    reserved INTEGER NOT NULL CHECK(reserved>0)
);
"""
SCHEMA += BUDGET_SCHEMA


@dataclass(frozen=True)
class ReportReview:
    id: int
    revision: int
    state: str
    context: ReportContext = field(repr=False)
    extraction: ReportExtraction = field(repr=False)
    issues: tuple[str, ...]


def _schema(db: sqlite3.Connection) -> list:
    return db.execute(
        "SELECT type,name,sql FROM sqlite_schema "
        "WHERE name NOT GLOB 'sqlite_*' ORDER BY type,name"
    ).fetchall()


def _create(db: sqlite3.Connection, schema: str = SCHEMA) -> None:
    for statement in schema.split(";"):
        if statement.strip():
            db.execute(statement)


def _identity(db: sqlite3.Connection) -> tuple[int, int]:
    return (
        db.execute("PRAGMA application_id").fetchone()[0],
        db.execute("PRAGMA user_version").fetchone()[0],
    )


def _operator(actor: str, revision: int) -> None:
    if not isinstance(actor, str) or not actor.strip() or len(actor) > 128:
        raise ValueError("Invalid report actor.")
    if type(revision) is not int or not 0 <= revision < 2**63 - 1:
        raise ValueError("Invalid report revision.")


def _load(db: sqlite3.Connection, draft_id: int) -> sqlite3.Row:
    if type(draft_id) is not int or not 1 <= draft_id <= 2**63 - 1:
        raise ValueError("Invalid report ID.")
    row = db.execute("SELECT * FROM report_drafts WHERE id=?", (draft_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown report draft.")
    return row


def _context(row: sqlite3.Row) -> ReportContext:
    return ReportContext(
        row["source"],
        row["sender"],
        row["user_id"],
        row["issue_id"],
        date.fromisoformat(row["received_date"]),
        row["text"],
    )


def _pending(row: sqlite3.Row, revision: int) -> None:
    if row["revision"] != revision or row["state"] != "review":
        raise ValueError("Stale or closed report review.")


def _audit(
    db: sqlite3.Connection, draft_id: int, revision: int, action: str, actor: str
) -> None:
    db.execute(
        "INSERT INTO report_audit VALUES(?,?,?,?)", (draft_id, revision, action, actor)
    )


class ReportStore:
    """Trusted local API; no module selection or HTTP mounting yet."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        private_file(path)
        for suffix in ("-wal", "-shm", "-journal"):
            private_file(Path(str(path) + suffix), create=False)
        with closing(sqlite3.connect(path, timeout=15, isolation_level=None)) as db:
            db.execute("BEGIN IMMEDIATE")
            actual = _schema(db)
            identity = _identity(db)
            if not actual and identity == (0, 0):
                _create(db)
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            else:
                with closing(sqlite3.connect(":memory:")) as expected:
                    version = identity[1]
                    if identity[0] != APPLICATION_ID or version not in (
                        1,
                        SCHEMA_VERSION,
                    ):
                        raise ValueError("Incompatible work report database.")
                    _create(expected, SCHEMA_V1 if version == 1 else SCHEMA)
                    if actual != _schema(expected):
                        raise ValueError("Incompatible work report database.")
                    if version == 1:
                        _create(db, BUDGET_SCHEMA)
                        db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            db.commit()

    @contextmanager
    def _tx(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(
            sqlite3.connect(self.path, timeout=15, isolation_level=None)
        ) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if _identity(db) != (APPLICATION_ID, SCHEMA_VERSION):
                raise ValueError("Incompatible work report database.")
            yield db
            db.commit()

    def reserve_extraction(
        self,
        message_id: str,
        context: ReportContext,
        catalog: TimeCatalog,
        daily_calls: int,
    ) -> int | None:
        """Reserve one local attempt or return the already staged identical draft."""
        require_reference(context, catalog)
        if not message_id.strip() or len(message_id) > 512:
            raise ValueError("Invalid report message identifier.")
        if type(daily_calls) is not int or not 1 <= daily_calls <= 10_000:
            raise ValueError("Invalid report inference limit.")
        with self._tx(True) as db:
            row = db.execute(
                "SELECT * FROM report_drafts WHERE source=? AND message_id=?",
                (context.source, message_id),
            ).fetchone()
            if row is not None:
                if _context(row) != context:
                    raise ValueError("Conflicting report identity.")
                return row["id"]
            day = int(time.time() // 86400)
            used = db.execute(
                "SELECT reserved FROM report_call_budget WHERE utc_day=?", (day,)
            ).fetchone()
            if used is not None and used[0] >= daily_calls:
                raise InferenceBudgetExceeded
            db.execute(
                """INSERT INTO report_call_budget VALUES(?,1)
                ON CONFLICT(utc_day) DO UPDATE SET reserved=reserved+1""",
                (day,),
            )
        return None

    def stage(
        self,
        message_id: str,
        context: ReportContext,
        result: ReportExtraction,
        catalog: TimeCatalog,
    ) -> int:
        if (
            not isinstance(message_id, str)
            or not message_id.strip()
            or len(message_id) > 512
        ):
            raise ValueError("Invalid report message identifier.")
        validate_report(context, result, catalog)
        result = ReportExtraction.model_validate(result.model_dump())
        with self._tx(True) as db:
            row = db.execute(
                "SELECT * FROM report_drafts WHERE source=? AND message_id=?",
                (context.source, message_id),
            ).fetchone()
            if row is not None:
                if _context(row) != context:
                    raise ValueError("Conflicting report identity.")
                return row["id"]
            cursor = db.execute(
                """INSERT INTO report_drafts
                (source,message_id,sender,user_id,issue_id,received_date,text,
                 payload,state,revision,actor)
                VALUES(?,?,?,?,?,?,?,?,'review',0,'pipeline')""",
                (
                    context.source,
                    message_id,
                    context.sender,
                    context.user_id,
                    context.issue_id,
                    context.received_date.isoformat(),
                    context.text,
                    result.model_dump_json(),
                ),
            )
            draft_id = cursor.lastrowid
            _audit(db, draft_id, 0, "stage", "pipeline")
            return draft_id

    def review(self, draft_id: int, catalog: TimeCatalog) -> ReportReview:
        with self._tx() as db:
            row = _load(db, draft_id)
            context = _context(row)
            result = ReportExtraction.model_validate_json(row["payload"])
            return ReportReview(
                draft_id,
                row["revision"],
                row["state"],
                context,
                result,
                validate_report(context, result, catalog),
            )

    def revise(
        self,
        draft_id: int,
        revision: int,
        result: ReportExtraction,
        catalog: TimeCatalog,
        *,
        actor: str,
    ) -> int:
        _operator(actor, revision)
        result = ReportExtraction.model_validate(result.model_dump())
        with self._tx(True) as db:
            row = _load(db, draft_id)
            _pending(row, revision)
            validate_report(_context(row), result, catalog)
            db.execute(
                "UPDATE report_drafts SET payload=?,revision=?,actor=? WHERE id=?",
                (result.model_dump_json(), revision + 1, actor, draft_id),
            )
            _audit(db, draft_id, revision + 1, "revise", actor)
            return revision + 1

    def resolve(
        self,
        draft_id: int,
        revision: int,
        catalog: TimeCatalog,
        *,
        actor: str,
        approve: bool,
    ) -> None:
        """Human approval pins the local reference title; no automatic export."""
        _operator(actor, revision)
        if type(approve) is not bool:
            raise ValueError("Explicit report decision required.")
        state = "approved" if approve else "rejected"
        with self._tx(True) as db:
            row = _load(db, draft_id)
            context = _context(row)
            issue = require_reference(context, catalog)
            if (
                row["state"] == state
                and row["revision"] == revision
                and row["actor"] == actor
            ):
                return
            _pending(row, revision)
            if approve:
                result = ReportExtraction.model_validate_json(row["payload"])
                if validate_report(context, result, catalog):
                    raise ValueError("Unresolved report review issues.")
            db.execute(
                "UPDATE report_drafts SET state=?,actor=?,reference_title=? WHERE id=?",
                (state, actor, issue.title if approve else None, draft_id),
            )
            _audit(db, draft_id, revision, state, actor)

    def render(self, draft_id: int, catalog: TimeCatalog) -> tuple[bytes, bytes]:
        """Approved JSON and plain text, no templates or filesystem side effects."""
        with self._tx() as db:
            row = _load(db, draft_id)
            context = _context(row)
            require_reference(context, catalog)
            if row["state"] != "approved":
                raise ValueError("Only approved reports may be rendered.")
            result = ReportExtraction.model_validate_json(row["payload"])
            if validate_report(context, result, catalog):
                raise ValueError("Invalid approved report.")
            facts = sorted(result.facts, key=lambda fact: fact.line)
            data = {
                "schema_version": 1,
                "report_id": draft_id,
                "revision": row["revision"],
                "reference_id": context.issue_id,
                "reference_title": row["reference_title"],
                "received_date": context.received_date.isoformat(),
                "facts": [fact.model_dump() for fact in facts],
            }
            rendered = json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2)
            lines = [
                "WORK REPORT",
                f"Reference: {context.issue_id} | {row['reference_title']}",
                f"Received: {context.received_date.isoformat()}",
                "",
            ]
            lines.extend(f"[{fact.kind}] {fact.evidence}" for fact in facts)
            return (
                (rendered + "\n").encode("utf-8"),
                ("\n".join(lines) + "\n").encode("utf-8"),
            )
