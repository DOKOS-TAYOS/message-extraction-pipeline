"""SQLite queue, order state and atomic audit operations (one worker process)."""

import json
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from app.domain import Order
from app.recovery import InferenceFailure, retry_delay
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
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        private_file(path)
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(path) + suffix)
            private_file(sidecar, create=False)
        db = sqlite3.connect(path)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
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
            db.commit()
        finally:
            db.close()

    @contextmanager
    def tx(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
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

    @staticmethod
    def _open_order(db: sqlite3.Connection, customer: str) -> sqlite3.Row | None:
        return db.execute(
            "SELECT * FROM orders WHERE customer=? AND status='open'", (customer,)
        ).fetchone()

    @staticmethod
    def _same_base(job: dict, current: sqlite3.Row | None) -> bool:
        return job["base_order"] == (current["id"] if current else None) and job[
            "base_version"
        ] == (current["version"] if current else None)

    @staticmethod
    def _snapshot(value: str | None) -> str:
        if value:
            order = Order.model_validate_json(value)
            if order.lines:
                return order.model_dump_json()
        return "null"

    @classmethod
    def _capture(cls, db: sqlite3.Connection, jid: int, customer: str) -> None:
        current = cls._open_order(db, customer)
        previous = db.execute(
            """SELECT id,proposed FROM jobs WHERE customer=? AND id<?
            AND state='review' ORDER BY id DESC LIMIT 1""",
            (customer, jid),
        ).fetchone()
        snapshot = current["snapshot"] if current else None
        if previous and previous["proposed"] is not None:
            snapshot = previous["proposed"]
        db.execute(
            """UPDATE jobs SET base_order=?,base_version=?,base_snapshot=?,context_job=?
            WHERE id=?""",
            (
                current["id"] if current else None,
                current["version"] if current else None,
                cls._snapshot(snapshot),
                previous["id"] if previous else None,
                jid,
            ),
        )

    @staticmethod
    def _next_batch(
        db: sqlite3.Connection, now: float, debounce: int, max_wait: int, limit: int
    ) -> tuple[str, list[str]] | None:
        # A review does not block inference. A pending retry still preserves
        # processing order for that contact, but not for other contacts.
        customers = db.execute(
            """SELECT customer FROM messages m WHERE job_id IS NULL
            AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.customer=m.customer
            AND j.state IN ('queued','processing'))
            GROUP BY customer ORDER BY MIN(received),customer"""
        )
        for row in customers:
            customer = row["customer"]
            messages = db.execute(
                """SELECT id,received FROM messages WHERE customer=? AND job_id IS NULL
                ORDER BY received,id LIMIT ?""",
                (customer, limit),
            ).fetchall()
            first = last = messages[0]["received"]
            ids = []
            for message in messages:
                received = message["received"]
                if ids and (
                    (debounce > 0 and received - last >= debounce)
                    or (max_wait > 0 and received - first >= max_wait)
                ):
                    break
                ids.append(message["id"])
                last = received
            if (
                len(ids) < len(messages)
                or len(ids) == limit
                or now - last >= debounce
                or now - first >= max_wait
            ):
                return customer, ids
        return None

    def claim(self, debounce: int, max_wait: int, max_messages: int) -> dict | None:
        now = time.time()
        with self.tx(True) as db:
            if db.execute(
                "SELECT 1 FROM inference_pause WHERE next_retry_at>?", (now,)
            ).fetchone():
                return None
            job = db.execute(
                """SELECT * FROM jobs j WHERE state='queued' AND next_attempt<=?
                AND NOT EXISTS (SELECT 1 FROM jobs p WHERE p.customer=j.customer
                AND p.id<j.id AND p.state IN ('queued','processing'))
                ORDER BY id LIMIT 1""",
                (now,),
            ).fetchone()
            if job:
                jid = job["id"]
                # Reprocessing explicitly clears the captured context.
                if job["base_snapshot"] is None and job["review_revision"]:
                    self._capture(db, jid, job["customer"])
            else:
                batch = self._next_batch(db, now, debounce, max_wait, max_messages)
                if batch is None:
                    return None
                customer, ids = batch
                jid = db.execute(
                    "INSERT INTO jobs(customer,state,created) VALUES(?,'queued',?)",
                    (customer, now),
                ).lastrowid
                self._capture(db, jid, customer)
                db.executemany(
                    "UPDATE messages SET job_id=? WHERE id=?",
                    ((jid, mid) for mid in ids),
                )
            db.execute(
                "UPDATE jobs SET state='processing', attempts=attempts+1, "
                "audio_claim_attempt=attempts+1 WHERE id=?",
                (jid,),
            )
            return dict(db.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())

    @staticmethod
    def _context(db: sqlite3.Connection, job: dict) -> tuple[Order | None, list[dict]]:
        snapshot = job.get("base_snapshot")
        if snapshot is None:
            record = db.execute(
                "SELECT snapshot FROM orders WHERE id=?", (job["base_order"],)
            ).fetchone()
            snapshot = record["snapshot"] if record else "null"
        rows = db.execute(
            "SELECT id, text, ts FROM messages WHERE job_id=? ORDER BY ts, received, id",
            (job["id"],),
        ).fetchall()
        current = Order.model_validate_json(snapshot) if snapshot != "null" else None
        return current, [dict(row) for row in rows]

    def context(self, job: dict) -> tuple[Order | None, list[dict]]:
        with self.tx() as db:
            return self._context(db, job)

    @classmethod
    def _review_gate(cls, db: sqlite3.Connection, job: dict) -> dict:
        earlier = db.execute(
            """SELECT id FROM jobs WHERE customer=? AND id<?
            AND state IN ('queued','processing','review') ORDER BY id LIMIT 1""",
            (job["customer"], job["id"]),
        ).fetchone()
        if earlier:
            return {"state": "blocked", "earlier_job": earlier["id"]}
        current = cls._open_order(db, job["customer"])
        predecessor = job.get("context_job")
        if predecessor is not None:
            previous = db.execute(
                "SELECT state FROM jobs WHERE id=?", (predecessor,)
            ).fetchone()
            actual = cls._snapshot(current["snapshot"] if current else None)
            if (
                previous is None
                or previous["state"] != "applied"
                or actual != job["base_snapshot"]
            ):
                return {"state": "stale", "earlier_job": predecessor}
        elif not cls._same_base(job, current):
            return {"state": "stale", "earlier_job": None}
        return {"state": "ready", "earlier_job": None}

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
            row = db.execute(
                "SELECT * FROM jobs WHERE id=? AND state='review'", (jid,)
            ).fetchone()
            if not row:
                raise ValueError("La revisión ya no está pendiente.")
            job = dict(row)
            self._check_revision(job, revision)
            if self._review_gate(db, job)["state"] == "blocked":
                raise ValueError("Resuelve primero el lote anterior.")
            db.execute(
                """UPDATE jobs SET state='queued',next_attempt=0,base_snapshot=NULL,
                context_job=NULL,proposed=NULL,review_options=NULL,issues=NULL,result=NULL,
                retry_baseline=attempts-audio_deferrals,
                review_revision=review_revision+1 WHERE id=?""",
                (jid,),
            )
            self._audit(db, jid, None, "reprocess", actor, "")

    @staticmethod
    def _check_revision(job: dict, revision: int | None) -> None:
        if revision != job["review_revision"] and (
            revision is not None or job["review_revision"] != 0
        ):
            raise ValueError("La revisión ha cambiado; vuelve a abrirla.")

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
        day = now.date().isoformat()
        month = day[:7] + "-01"
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        month_start = day_start.replace(day=1)
        with self.tx(True) as db:
            for limit, start in ((daily_calls, day), (monthly_calls, month)):
                if (
                    limit
                    and db.execute(
                        "SELECT COALESCE(SUM(calls), 0) FROM inference_calls WHERE day>=?",
                        (start,),
                    ).fetchone()[0]
                    >= limit
                ):
                    return False
            for limit, start_time in (
                (daily_tokens, day_start),
                (monthly_tokens, month_start),
            ):
                if (
                    limit
                    and db.execute(
                        """SELECT COALESCE(SUM(input_tokens+output_tokens), 0)
                    FROM usage WHERE ts>=?""",
                        (start_time.timestamp(),),
                    ).fetchone()[0]
                    >= limit
                ):
                    return False
            db.execute(
                """INSERT INTO inference_calls(day,calls) VALUES(?,1)
                ON CONFLICT(day) DO UPDATE SET calls=calls+1""",
                (day,),
            )
            # A local budget pause is resolved by a successful reservation,
            # even if the subsequent model request fails for another reason.
            db.execute("DELETE FROM inference_pause WHERE category='budget'")
            return True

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
        counts = tuple(usage.get(key, 0) for key in ("input_tokens", "output_tokens"))
        if any(type(n) is not int or not 0 <= n <= 2**31 - 1 for n in counts):
            raise ValueError("Invalid inference usage counters")
        with self.tx(True) as db:
            db.execute(
                "INSERT INTO usage(job_id, model, input_tokens, output_tokens, ts) VALUES(?,?,?,?,?)",
                (
                    jid,
                    model,
                    counts[0],
                    counts[1],
                    time.time(),
                ),
            )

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
            previous = db.execute("SELECT * FROM inference_pause WHERE id=1").fetchone()
            same = previous is not None and previous["category"] == failure.category
            failures = previous["failures"] + 1 if same else 1
            since = previous["since"] if previous is not None else now
            next_retry = now + retry_delay(
                failure, failures, transient_seconds, maximum_seconds, action_seconds
            )
            cursor = db.execute(
                """UPDATE jobs SET state='queued',next_attempt=0,
                retry_baseline=retry_baseline+1
                WHERE id=? AND state='processing' AND attempts=?""",
                (job["id"], job["attempts"]),
            )
            if cursor.rowcount != 1:
                raise ValueError("Inference job changed before deferral")
            db.execute(
                """INSERT INTO inference_pause VALUES(1,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET category=excluded.category,
                code=excluded.code,since=excluded.since,
                last_failure_at=excluded.last_failure_at,
                next_retry_at=excluded.next_retry_at,failures=excluded.failures""",
                (failure.category, failure.code, since, now, next_retry, failures),
            )
            return {"next_retry_at": next_retry, "failures": failures}

    def clear_inference_pause(self) -> bool:
        """Clear a provider outage after a real successful primary inference."""
        with self.tx(True) as db:
            return db.execute("DELETE FROM inference_pause WHERE id=1").rowcount == 1

    @staticmethod
    def _pause_status(db: sqlite3.Connection) -> dict | None:
        row = db.execute("SELECT * FROM inference_pause WHERE id=1").fetchone()
        if row is None:
            return None
        now = time.time()
        waiting = db.execute(
            """SELECT
            (SELECT COUNT(*) FROM messages WHERE job_id IS NULL) +
            (SELECT COUNT(*) FROM messages m JOIN jobs j ON m.job_id=j.id
             WHERE j.state IN ('queued','processing'))"""
        ).fetchone()[0]
        return {
            "category": row["category"],
            "code": row["code"],
            "since": row["since"],
            "last_failure_at": row["last_failure_at"],
            "next_retry_at": row["next_retry_at"],
            "failures": row["failures"],
            "duration_seconds": max(0, int(now - row["since"])),
            "retry_in_seconds": max(0, int(row["next_retry_at"] - now)),
            "waiting_messages": waiting,
        }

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

    @staticmethod
    def _audit(
        db: sqlite3.Connection,
        jid: int | None,
        oid: int | None,
        action: str,
        actor: str,
        detail: str,
    ) -> None:
        db.execute(
            "INSERT INTO audit(job_id, order_id, action, actor, detail, ts) VALUES(?,?,?,?,?,?)",
            (jid, oid, action, actor, detail, time.time()),
        )

    def _apply(
        self, db: sqlite3.Connection, job: dict, order: Order, actor: str
    ) -> None:
        current = self._open_order(db, job["customer"])
        if not self._same_base(job, current):
            raise ValueError("Order state changed; review required.")
        snapshot = order.model_dump_json()
        status = "open" if order.lines else "cancelled"
        now = time.time()
        if current:
            oid = current["id"]
            db.execute(
                "UPDATE orders SET snapshot=?, version=version+1, status=?, updated=? WHERE id=?",
                (snapshot, status, now, oid),
            )
        elif order.lines:
            oid = db.execute(
                "INSERT INTO orders(customer, snapshot, version, status, updated) VALUES(?,?,1,?,?)",
                (job["customer"], snapshot, status, now),
            ).lastrowid
        else:
            raise ValueError("No order to cancel.")
        db.execute(
            "UPDATE audio_messages SET media_id=NULL WHERE message_id IN "
            "(SELECT id FROM messages WHERE job_id=?)",
            (job["id"],),
        )
        self._audit(db, job["id"], oid, "apply", actor, snapshot)
        db.execute(
            "UPDATE jobs SET state='applied', proposed=?, review_options=NULL, finished=? WHERE id=?",
            (snapshot, now, job["id"]),
        )

    def _ignore(
        self, db: sqlite3.Connection, jid: int, actor: str, detail: str
    ) -> None:
        db.execute(
            "UPDATE audio_messages SET media_id=NULL WHERE message_id IN "
            "(SELECT id FROM messages WHERE job_id=?)",
            (jid,),
        )
        db.execute(
            "UPDATE jobs SET state='ignored', review_options=NULL, finished=? WHERE id=?",
            (time.time(), jid),
        )
        self._audit(db, jid, None, "ignore", actor, detail)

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
            updated = db.execute(
                "UPDATE jobs SET proposed=?, review_options=?, issues=?, result=? WHERE id=? AND state='processing' AND attempts=?",
                (
                    proposal.model_dump_json() if proposal else None,
                    json.dumps(
                        {
                            scope: order.model_dump() if order is not None else None
                            for scope, order in review_options.items()
                        },
                        ensure_ascii=False,
                    )
                    if review_options is not None
                    else None,
                    json.dumps(issues, ensure_ascii=False),
                    result,
                    job["id"],
                    job["attempts"],
                ),
            )
            if updated.rowcount != 1:
                raise ValueError("Job is no longer being processed by this attempt.")
            # A provisional context always requires human review, even if the
            # predecessor was approved while inference was running.
            auto = (
                auto
                and review_options is None
                and not job.get("review_revision")
                and job.get("context_job") is None
                and not db.execute(
                    "SELECT 1 FROM audio_messages a JOIN messages m "
                    "ON a.message_id=m.id WHERE m.job_id=? LIMIT 1",
                    (job["id"],),
                ).fetchone()
                and self._review_gate(db, job)["state"] == "ready"
            )
            if auto and not issues and non_order:
                self._ignore(db, job["id"], "system", "non_order")
            elif auto and not issues and proposal:
                self._apply(db, job, proposal, "system")
            else:
                db.execute("UPDATE jobs SET state='review' WHERE id=?", (job["id"],))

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
            row = db.execute(
                "SELECT * FROM jobs WHERE id=? AND state='review'", (jid,)
            ).fetchone()
            if not row:
                raise ValueError("Review is no longer pending.")
            job = dict(row)
            self._check_revision(job, revision)
            gate = self._review_gate(db, job)
            if gate["state"] == "blocked":
                raise ValueError("Resuelve primero el lote anterior.")
            if order is None:
                self._ignore(db, jid, actor, "manual")
                return
            if gate["state"] == "stale":
                raise ValueError("Contexto desactualizado. Reprocesa el lote.")
            expected_scope = "new" if new_order else "apply"
            if (
                order.lines
                and (job["review_options"] is not None or scope is not None)
                and scope != expected_scope
            ):
                raise ValueError("Selecciona explícitamente el alcance del pedido.")
            if job["context_job"] is not None:
                current = self._open_order(db, job["customer"])
                job.update(
                    base_order=current["id"] if current else None,
                    base_version=current["version"] if current else None,
                )
            if new_order:
                current = self._open_order(db, job["customer"])
                if not current or not self._same_base(job, current) or not order.lines:
                    raise ValueError("No matching open order to close.")
                self._close(db, current["id"], actor, jid, "new order")
                job.update(base_order=None, base_version=None)
            self._apply(db, job, order, actor)

    def _close(
        self, db: sqlite3.Connection, oid: int, actor: str, jid: int | None, detail: str
    ) -> None:
        db.execute(
            "UPDATE orders SET status='closed', version=version+1, updated=? WHERE id=?",
            (time.time(), oid),
        )
        self._audit(db, jid, oid, "close", actor, detail)

    def close(self, oid: int, actor: str) -> None:
        with self.tx(True) as db:
            row = db.execute(
                "SELECT * FROM orders WHERE id=? AND status='open'", (oid,)
            ).fetchone()
            if not row:
                raise ValueError("Order is not open.")
            pending = db.execute(
                """
                SELECT 1 FROM jobs WHERE customer=? AND state IN ('queued','processing','review')
                UNION SELECT 1 FROM messages WHERE customer=? AND job_id IS NULL LIMIT 1
            """,
                (row["customer"], row["customer"]),
            ).fetchone()
            if pending:
                raise ValueError("Customer has unresolved messages.")
            self._close(db, oid, actor, None, "")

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
            pending = db.execute("""
                SELECT 1 FROM messages WHERE job_id IS NULL
                UNION SELECT 1 FROM jobs WHERE state IN ('queued','processing','review') LIMIT 1
            """).fetchone()
            if pending:
                raise ValueError(
                    "Resolve all pending messages before exporting to avoid stale orders."
                )
            rows = db.execute(
                "SELECT * FROM orders WHERE status IN ('open','closed') ORDER BY id"
            )
            return [
                dict(row)
                for row in rows
                if not delivery
                or Order.model_validate_json(row["snapshot"]).delivery_date == delivery
            ]
