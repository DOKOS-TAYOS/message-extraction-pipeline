"""SQLite queue, order state and atomic audit operations (one worker process)."""

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.domain import Order

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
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
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    customer TEXT NOT NULL,
    text TEXT NOT NULL,
    ts INTEGER NOT NULL,
    received REAL NOT NULL,
    job_id INTEGER REFERENCES jobs(id)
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
CREATE TABLE IF NOT EXISTS flow_events (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs(id),
    attempt INTEGER NOT NULL,
    phase TEXT NOT NULL,
    ts REAL NOT NULL,
    data TEXT NOT NULL
);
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
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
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

    def claim(self, debounce: int, max_wait: int, max_messages: int) -> dict | None:
        now = time.time()
        with self.tx(True) as db:
            job = db.execute(
                "SELECT * FROM jobs WHERE state='queued' AND next_attempt<=? ORDER BY id LIMIT 1",
                (now,),
            ).fetchone()
            if job:
                jid = job["id"]
            else:
                # A customer can have only one unresolved batch; review blocks only that customer.
                row = db.execute(
                    """
                    SELECT customer FROM messages m
                    WHERE job_id IS NULL AND NOT EXISTS (
                        SELECT 1 FROM jobs j WHERE j.customer=m.customer
                        AND j.state IN ('queued','processing','review')
                    )
                    GROUP BY customer
                    HAVING MAX(received)<=? OR MIN(received)<=?
                    ORDER BY MIN(received) LIMIT 1
                """,
                    (now - debounce, now - max_wait),
                ).fetchone()
                if not row:
                    return None
                customer = row["customer"]
                current = self._open_order(db, customer)
                jid = db.execute(
                    """
                    INSERT INTO jobs(customer, state, base_order, base_version, created)
                    VALUES(?,'queued',?,?,?)
                """,
                    (
                        customer,
                        current["id"] if current else None,
                        current["version"] if current else None,
                        now,
                    ),
                ).lastrowid
                db.execute(
                    """
                    UPDATE messages SET job_id=? WHERE id IN (
                        SELECT id FROM messages WHERE customer=? AND job_id IS NULL
                        ORDER BY ts, received, id LIMIT ?
                    )
                """,
                    (jid, customer, max_messages),
                )
            db.execute(
                "UPDATE jobs SET state='processing', attempts=attempts+1 WHERE id=?",
                (jid,),
            )
            return dict(db.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())

    def context(self, job: dict) -> tuple[Order | None, list[dict]]:
        with self.tx() as db:
            record = db.execute(
                "SELECT * FROM orders WHERE id=?", (job["base_order"],)
            ).fetchone()
            rows = db.execute(
                "SELECT id, text, ts FROM messages WHERE job_id=? ORDER BY ts, received, id",
                (job["id"],),
            ).fetchall()
            return Order.model_validate_json(record["snapshot"]) if record else None, [
                dict(row) for row in rows
            ]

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

    def usage(self, jid: int, model: str, usage: dict) -> None:
        with self.tx(True) as db:
            db.execute(
                "INSERT INTO usage(job_id, model, input_tokens, output_tokens, ts) VALUES(?,?,?,?,?)",
                (
                    jid,
                    model,
                    int(usage.get("input_tokens", 0)),
                    int(usage.get("output_tokens", 0)),
                    time.time(),
                ),
            )

    def fail(self, job: dict, reason: str, max_attempts: int) -> None:
        state = "review" if job["attempts"] >= max_attempts else "queued"
        delay = min(300, 2 ** min(job["attempts"], 10) * 5)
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
        self._audit(db, job["id"], oid, "apply", actor, snapshot)
        db.execute(
            "UPDATE jobs SET state='applied', proposed=?, finished=? WHERE id=?",
            (snapshot, now, job["id"]),
        )

    def _ignore(
        self, db: sqlite3.Connection, jid: int, actor: str, detail: str
    ) -> None:
        db.execute(
            "UPDATE jobs SET state='ignored', finished=? WHERE id=?", (time.time(), jid)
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
    ) -> None:
        with self.tx(True) as db:
            updated = db.execute(
                "UPDATE jobs SET proposed=?, issues=?, result=? WHERE id=? AND state='processing' AND attempts=?",
                (
                    proposal.model_dump_json() if proposal else None,
                    json.dumps(issues, ensure_ascii=False),
                    result,
                    job["id"],
                    job["attempts"],
                ),
            )
            if updated.rowcount != 1:
                raise ValueError("Job is no longer being processed by this attempt.")
            if auto and not issues and non_order:
                self._ignore(db, job["id"], "system", "non_order")
            elif auto and not issues and proposal:
                self._apply(db, job, proposal, "system")
            else:
                db.execute("UPDATE jobs SET state='review' WHERE id=?", (job["id"],))

    def resolve(
        self, jid: int, order: Order | None, actor: str, new_order: bool = False
    ) -> None:
        with self.tx(True) as db:
            row = db.execute(
                "SELECT * FROM jobs WHERE id=? AND state='review'", (jid,)
            ).fetchone()
            if not row:
                raise ValueError("Review is no longer pending.")
            if order is None:
                self._ignore(db, jid, actor, "manual")
                return
            job = dict(row)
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
