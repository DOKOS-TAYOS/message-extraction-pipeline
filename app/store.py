"""SQLite queue, order state and atomic audit operations (one worker process)."""

import json
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from app import inference_store, order_context, order_store
from app.data_scope import SCOPE_SCHEMA, check_database_scope, validate_scope_value
from app.db_identity import (
    mark_orders_database,
    require_orders_identity,
    validate_orders_database,
)
from app.domain import Order
from app.inbox import claim_next, select_next_batch
from app.recovery import InferenceFailure
from app.security import private_file
from app.sources import AUDIO_PENDING_TEXT, AudioMessage

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    customer TEXT NOT NULL,
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    audio_deferrals INTEGER NOT NULL DEFAULT 0,
    retry_baseline INTEGER NOT NULL DEFAULT 0,
    audio_claim_attempt INTEGER NOT NULL DEFAULT 0,
    next_attempt REAL NOT NULL DEFAULT 0,
    base_order INTEGER,
    base_version INTEGER,
    base_snapshot TEXT,
    context_job INTEGER,
    review_revision INTEGER NOT NULL DEFAULT 0,
    proposed TEXT,
    review_options TEXT,
    issues TEXT,
    result TEXT,
    created REAL NOT NULL,
    finished REAL
);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    customer TEXT NOT NULL,
    text TEXT NOT NULL,
    ts INTEGER NOT NULL,
    received REAL NOT NULL,
    job_id INTEGER REFERENCES jobs(id)
);
CREATE TABLE IF NOT EXISTS audio_messages (
    message_id TEXT PRIMARY KEY REFERENCES messages(id),
    media_id TEXT,
    phone_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audio_contrasts (
    message_id TEXT PRIMARY KEY REFERENCES audio_messages(message_id),
    alternate_text TEXT,
    status TEXT NOT NULL,
    primary_engine TEXT NOT NULL,
    secondary_engine TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    customer TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY,
    job_id INTEGER,
    order_id INTEGER,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    detail TEXT NOT NULL,
    ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
    id INTEGER PRIMARY KEY,
    job_id INTEGER,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS inference_calls (
    day TEXT PRIMARY KEY,
    calls INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS inference_pause (
    id INTEGER PRIMARY KEY CHECK(id=1),
    category TEXT NOT NULL,
    code TEXT NOT NULL,
    since REAL NOT NULL,
    last_failure_at REAL NOT NULL,
    next_retry_at REAL NOT NULL,
    failures INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS flow_events (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id),
    attempt INTEGER NOT NULL,
    phase TEXT NOT NULL,
    ts REAL NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS usage_ts ON usage(ts);
CREATE INDEX IF NOT EXISTS flow_events_job ON flow_events(job_id, id);
CREATE UNIQUE INDEX IF NOT EXISTS one_open ON orders(customer) WHERE status='open';
CREATE INDEX IF NOT EXISTS messages_queue ON messages(job_id, customer, received);
CREATE INDEX IF NOT EXISTS messages_customer_ts ON messages(customer, ts);
CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(state, next_attempt);
CREATE INDEX IF NOT EXISTS jobs_customer_state ON jobs(customer, state);
"""


class Store:
    def __init__(self, path: Path, *, data_scope: str = "") -> None:
        validate_scope_value(data_scope)
        self.path = path
        self.data_scope = data_scope
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        private_file(path)
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(path) + suffix)
            private_file(sidecar, create=False)
        db = sqlite3.connect(path, timeout=15, isolation_level=None)
        try:
            # Validate and migrate under one write lock. executescript would
            # implicitly commit the existing transaction.
            db.execute("BEGIN IMMEDIATE")
            schema = SCHEMA + SCOPE_SCHEMA if data_scope else SCHEMA
            validate_orders_database(db, schema)
            check_database_scope(db, data_scope, initialize=True)
            # SCHEMA contains only static table/index DDL, not trigger bodies.
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    db.execute(statement)
            # Additive migration; existing pending reviews retain their version checks.
            columns = {row[1] for row in db.execute("PRAGMA table_info(jobs)")}
            for name, definition in (
                ("base_snapshot", "TEXT"),
                ("context_job", "INTEGER"),
                ("review_revision", "INTEGER NOT NULL DEFAULT 0"),
                ("review_options", "TEXT"),
                ("audio_deferrals", "INTEGER NOT NULL DEFAULT 0"),
                ("retry_baseline", "INTEGER NOT NULL DEFAULT 0"),
                ("audio_claim_attempt", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if name not in columns:
                    db.execute(f"ALTER TABLE jobs ADD COLUMN {name} {definition}")
            # Older workers do not update audio_claim_attempt. Fail closed on
            # downgrade before they can send a placeholder to extraction.
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS audio_aware_claim
                BEFORE UPDATE OF state ON jobs
                WHEN NEW.state='processing' AND NEW.audio_claim_attempt<>NEW.attempts
                AND EXISTS (SELECT 1 FROM audio_messages a JOIN messages m
                    ON a.message_id=m.id WHERE m.job_id=NEW.id)
                BEGIN SELECT RAISE(ABORT,'Audio-aware worker required'); END
                """)
            db.execute("""
                CREATE TRIGGER IF NOT EXISTS audio_resolve_requires_cleared_media
                BEFORE UPDATE OF state ON jobs
                WHEN NEW.state IN ('applied','ignored')
                AND EXISTS (SELECT 1 FROM audio_messages a JOIN messages m
                    ON a.message_id=m.id WHERE m.job_id=NEW.id
                    AND a.media_id IS NOT NULL)
                BEGIN SELECT RAISE(ABORT,'Resolve pending audio with audio-aware worker'); END
                """)
            mark_orders_database(db)
            db.commit()
            db.execute("PRAGMA journal_mode=WAL")
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @contextmanager
    def tx(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            require_orders_identity(db)
            check_database_scope(db, self.data_scope)
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def ingest(self, messages: list[tuple[str, str, str, int]]) -> int:
        with self.tx(True) as db:
            cursor = db.executemany(
                "INSERT OR IGNORE INTO messages(id, customer, text, ts, received) VALUES(?,?,?,?,?)",
                ((*message, time.time()) for message in messages),
            )
            return cursor.rowcount

    def ingest_whatsapp(
        self, events: list[tuple[str, str, str, int] | AudioMessage]
    ) -> int:
        """Commit mixed events and media references together before acknowledgement."""
        accepted = 0
        with self.tx(True) as db:
            for event in events:
                if isinstance(event, AudioMessage):
                    message = (
                        event.id,
                        event.customer,
                        AUDIO_PENDING_TEXT,
                        event.timestamp,
                    )
                else:
                    message = event
                cursor = db.execute(
                    "INSERT OR IGNORE INTO messages(id, customer, text, ts, received) "
                    "VALUES(?,?,?,?,?)",
                    (*message, time.time()),
                )
                accepted += cursor.rowcount
                if cursor.rowcount and isinstance(event, AudioMessage):
                    db.execute(
                        "INSERT INTO audio_messages(message_id,media_id,phone_id) "
                        "VALUES(?,?,?)",
                        (event.id, event.media_id, event.phone_id),
                    )
        return accepted

    def audio_for_job(self, jid: int) -> list[dict]:
        with self.tx() as db:
            rows = db.execute(
                """SELECT a.* FROM audio_messages a JOIN messages m
                ON a.message_id=m.id WHERE m.job_id=?
                ORDER BY m.ts,m.received,m.id""",
                (jid,),
            )
            return [dict(row) for row in rows]

    def complete_audio(
        self,
        job: dict,
        message_id: str,
        media_id: str,
        text: str,
        *,
        contrast: tuple[str | None, str, str, str] | None = None,
    ) -> None:
        if not text.strip() or len(text) > 100_000:
            raise ValueError("Invalid transcription")
        text.encode("utf-8")
        with self.tx(True) as db:
            cursor = db.execute(
                """UPDATE audio_messages SET media_id=NULL
                WHERE message_id=? AND media_id=? AND message_id IN
                (SELECT m.id FROM messages m JOIN jobs j ON m.job_id=j.id
                WHERE j.id=? AND j.state='processing' AND j.attempts=?)""",
                (message_id, media_id, job["id"], job["attempts"]),
            )
            if cursor.rowcount != 1:
                raise ValueError("Audio job changed before transcription commit")
            db.execute("UPDATE messages SET text=? WHERE id=?", (text, message_id))
            if contrast is not None:
                alternate, status, primary_engine, secondary_engine = contrast
                if alternate is not None:
                    if not alternate.strip() or len(alternate) > 100_000:
                        raise ValueError("Invalid alternate transcription")
                    alternate.encode("utf-8")
                if status not in {
                    "skipped",
                    "unavailable",
                    "lexical_agreement",
                    "disagreement",
                    "critical_disagreement",
                }:
                    raise ValueError("Invalid contrast status")
                db.execute(
                    "INSERT INTO audio_contrasts VALUES(?,?,?,?,?)",
                    (message_id, alternate, status, primary_engine, secondary_engine),
                )

    @staticmethod
    def _audio_contrasts(db: sqlite3.Connection, jid: int) -> list[dict]:
        rows = db.execute(
            """SELECT a.* FROM audio_contrasts a JOIN messages m
            ON a.message_id=m.id WHERE m.job_id=? ORDER BY m.ts,m.received,m.id""",
            (jid,),
        )
        return [dict(row) for row in rows]

    def audio_contrasts(self, jid: int) -> list[dict]:
        with self.tx() as db:
            return self._audio_contrasts(db, jid)

    def recover(self) -> None:
        with self.tx(True) as db:
            db.execute("UPDATE jobs SET state='queued' WHERE state='processing'")

    _open_order = staticmethod(order_context.open_order)
    _same_base = staticmethod(order_context.same_base)
    _snapshot = staticmethod(order_context.canonical_snapshot)
    _capture = staticmethod(order_context.capture)

    @staticmethod
    def _next_batch(
        db: sqlite3.Connection, now: float, debounce: int, max_wait: int, limit: int
    ) -> tuple[str, list[str]] | None:
        return select_next_batch(db, now, debounce, max_wait, limit)

    def claim(
        self,
        debounce: int,
        max_wait: int,
        max_messages: int,
        *,
        retry_budget: inference_store.TextRetryBudget | None = None,
    ) -> dict | None:
        now = time.time()
        with self.tx(True) as db:
            return claim_next(
                db,
                now,
                debounce,
                max_wait,
                max_messages,
                capture_context=self._capture,
                needs_recapture=order_context.needs_recapture,
                select_batch=self._next_batch,
                retry_budget=retry_budget,
            )

    _context = staticmethod(order_context.context)

    def context(self, job: dict) -> tuple[Order | None, list[dict]]:
        with self.tx() as db:
            return self._context(db, job)

    _review_gate = staticmethod(order_context.review_gate)

    def review_gate(self, job: dict) -> dict:
        with self.tx() as db:
            return self._review_gate(db, job)

    def review_rows(self) -> list[dict]:
        """Return the pending review list and gates from one read snapshot."""
        with self.tx() as db:
            rows = [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM jobs WHERE state='review' ORDER BY id LIMIT 100"
                )
            ]
            for row in rows:
                row["gate"] = self._review_gate(db, row)
            return rows

    def review_detail(self, jid: int) -> dict | None:
        """Shared consistent review data; callers select their public fields."""
        with self.tx() as db:
            row = db.execute(
                "SELECT * FROM jobs WHERE id=? AND state='review'", (jid,)
            ).fetchone()
            if row is None:
                return None
            job = dict(row)
            current, messages = self._context(db, job)
            contrasts = {
                item["message_id"]: item for item in self._audio_contrasts(db, jid)
            }
            for message in messages:
                message["contrast"] = contrasts.get(message["id"])
            return {
                "job": job,
                "current": current,
                "messages": messages,
                "gate": self._review_gate(db, job),
                "issues": json.loads(job["issues"] or "[]"),
                "proposed": json.loads(job["proposed"]) if job["proposed"] else None,
                "review_options": (
                    json.loads(job["review_options"]) if job["review_options"] else None
                ),
            }

    def reprocess(self, jid: int, revision: int | None, actor: str) -> None:
        with self.tx(True) as db:
            order_store.reprocess(db, jid, revision, actor)

    _check_revision = staticmethod(order_store.check_revision)

    def is_late(self, job: dict) -> bool:
        with self.tx() as db:
            row = db.execute(
                """
                SELECT 1 FROM messages old JOIN messages new ON new.job_id=?
                JOIN jobs j ON old.job_id=j.id
                WHERE old.customer=? AND j.id<?
                AND j.state IN ('applied','ignored') AND old.ts > new.ts LIMIT 1
            """,
                (job["id"], job["customer"], job["id"]),
            ).fetchone()
            return row is not None

    def reserve_inference(
        self,
        daily_calls: int,
        monthly_calls: int,
        daily_tokens: int,
        monthly_tokens: int,
    ) -> bool:
        """Reserve a call before sending it, including retries and fallback."""
        now = datetime.now(timezone.utc)
        with self.tx(True) as db:
            return inference_store.reserve_call(
                db, now, daily_calls, monthly_calls, daily_tokens, monthly_tokens
            )

    def purge_processed_text(self, days: int) -> int:
        """Clear only resolved text and model outputs, retaining message IDs."""
        if days < 1:
            raise ValueError("Retention days must be positive")
        cutoff = time.time() - days * 86400
        with self.tx(True) as db:
            db.execute("PRAGMA secure_delete=ON")
            result = db.execute(
                """UPDATE messages SET text='' WHERE text<>'' AND job_id IN
                (SELECT id FROM jobs WHERE state IN ('applied','ignored')
                AND finished < ?)""",
                (cutoff,),
            )
            db.execute(
                """UPDATE audio_contrasts SET alternate_text=NULL WHERE message_id IN
                (SELECT m.id FROM messages m JOIN jobs j ON m.job_id=j.id
                WHERE j.state IN ('applied','ignored') AND j.finished < ?)""",
                (cutoff,),
            )
            db.execute(
                """UPDATE jobs SET result=NULL,issues=NULL
                WHERE state IN ('applied','ignored') AND finished < ?""",
                (cutoff,),
            )
            return result.rowcount

    def usage(self, jid: int, model: str, usage: dict) -> None:
        counts = inference_store.usage_counts(usage)
        with self.tx(True) as db:
            inference_store.record_usage(db, jid, model, counts)

    def defer_audio(self, job: dict, pending_before: int) -> bool:
        """Yield only after durable progress, retaining a monotonic attempt ID."""
        with self.tx(True) as db:
            remaining = db.execute(
                """SELECT COUNT(*) FROM audio_messages a JOIN messages m
                ON a.message_id=m.id WHERE m.job_id=? AND a.media_id IS NOT NULL""",
                (job["id"],),
            ).fetchone()[0]
            if not 0 < remaining < pending_before:
                return False
            cursor = db.execute(
                """UPDATE jobs SET state='queued',next_attempt=0,
                audio_deferrals=audio_deferrals+1
                WHERE id=? AND state='processing' AND attempts=?""",
                (job["id"], job["attempts"]),
            )
            if cursor.rowcount != 1:
                raise ValueError("Audio job changed before continuation")
            return True

    def defer_inference(
        self,
        job: dict,
        failure: InferenceFailure,
        *,
        transient_seconds: int,
        maximum_seconds: int,
        action_seconds: int,
    ) -> dict:
        """Atomically retain the job and suspend new claims across restarts."""
        now = time.time()
        with self.tx(True) as db:
            return inference_store.defer_inference(
                db,
                job,
                failure,
                now=now,
                transient_seconds=transient_seconds,
                maximum_seconds=maximum_seconds,
                action_seconds=action_seconds,
            )

    def clear_inference_pause(self) -> bool:
        """Clear a provider outage after a real successful primary inference."""
        with self.tx(True) as db:
            return inference_store.clear_pause(db)

    @staticmethod
    def _pause_status(db: sqlite3.Connection) -> dict | None:
        return inference_store.pause_status(db)

    def fail(self, job: dict, reason: str, max_attempts: int) -> None:
        # A time slice that durably completed audio is not a failed attempt.
        attempts = (
            job["attempts"]
            - job.get("audio_deferrals", 0)
            - job.get("retry_baseline", 0)
        )
        state = "review" if attempts >= max_attempts else "queued"
        delay = min(300, 2 ** min(attempts, 10) * 5)
        with self.tx(True) as db:
            db.execute(
                "UPDATE jobs SET state=?, next_attempt=?, issues=? WHERE id=? AND state='processing' AND attempts=?",
                (
                    state,
                    time.time() + delay,
                    json.dumps([reason]),
                    job["id"],
                    job["attempts"],
                ),
            )

    _audit = staticmethod(order_store.write_audit)
    _apply = staticmethod(order_store.apply_order)
    _ignore = staticmethod(order_store.ignore_job)
    _close = staticmethod(order_store.close_order)

    def finish(
        self,
        job: dict,
        proposal: Order | None,
        issues: list[str],
        result: str,
        non_order: bool,
        auto: bool,
        review_options: dict[str, Order | None] | None = None,
    ) -> None:
        with self.tx(True) as db:
            order_store.finish(
                db, job, proposal, issues, result, non_order, auto, review_options
            )

    def resolve(
        self,
        jid: int,
        order: Order | None,
        actor: str,
        new_order: bool = False,
        revision: int | None = None,
        scope: str | None = None,
    ) -> None:
        with self.tx(True) as db:
            order_store.resolve(db, jid, order, actor, new_order, revision, scope)

    def close(self, oid: int, actor: str) -> None:
        with self.tx(True) as db:
            order_store.close(db, oid, actor)

    def list_rows(self, sql: str, args: tuple = ()) -> list[dict]:
        with self.tx() as db:
            return [dict(row) for row in db.execute(sql, args)]

    def operational_counts(self) -> dict:
        with self.tx() as db:
            states = {
                row["state"]: row["n"]
                for row in db.execute(
                    "SELECT state, COUNT(*) AS n FROM jobs GROUP BY state"
                )
            }
            inbox = db.execute(
                "SELECT COUNT(*) AS n, MIN(received) AS oldest FROM messages WHERE job_id IS NULL"
            ).fetchone()
            oldest = db.execute(
                """SELECT MIN(created) FROM jobs
                WHERE state IN ('queued','processing','review')"""
            ).fetchone()[0]
            retries = db.execute(
                "SELECT COUNT(*) FROM jobs WHERE state='queued' AND attempts>0"
            ).fetchone()[0]
            now = time.time()
            return {
                "jobs": states,
                "pending_messages": inbox["n"],
                "oldest_pending_seconds": (
                    max(0, round(now - inbox["oldest"])) if inbox["oldest"] else None
                ),
                "oldest_unresolved_job_seconds": (
                    max(0, round(now - oldest)) if oldest else None
                ),
                "retry_waiting": retries,
                "inference_pause": self._pause_status(db),
                "last_message_received_at": db.execute(
                    "SELECT MAX(received) FROM messages"
                ).fetchone()[0],
                "last_usage_at": db.execute("SELECT MAX(ts) FROM usage").fetchone()[0],
            }

    def export_rows(self, delivery: str | None) -> list[dict]:
        with self.tx() as db:
            return order_store.export_rows(db, delivery)
