"""Bounded, privacy-conscious job traces shared by both operator frontends."""

import json
import logging
import sqlite3
import time

from app.store import Store

log = logging.getLogger(__name__)
TRACE_LIMIT = 4000


def record(store: Store, job: dict, phase: str, data: dict) -> None:
    # Only internal callers supply fixed event codes, counts and durations.
    # Never persist request/response bodies, evidence or the pseudonym mapping.
    try:
        with store.tx(True) as db:
            cursor = db.execute(
                """INSERT INTO flow_events(job_id,attempt,phase,ts,data)
                VALUES(?,?,?,?,?)""",
                (
                    job["id"],
                    job["attempts"],
                    phase,
                    time.time(),
                    json.dumps(data, ensure_ascii=True),
                ),
            )
            db.execute(
                "DELETE FROM flow_events WHERE id<=?",
                (cursor.lastrowid - TRACE_LIMIT,),
            )
    except sqlite3.Error:
        # Observability must not turn a successful inference into a retry.
        log.warning("Flow event unavailable for job %s", job["id"])


def overview(store: Store) -> dict:
    with store.tx() as db:
        pending = db.execute(
            "SELECT COUNT(*) FROM messages WHERE job_id IS NULL"
        ).fetchone()[0]
        messages = db.execute(
            """SELECT ts,received FROM messages WHERE job_id IS NULL
            ORDER BY received DESC LIMIT 30"""
        ).fetchall()
        jobs = db.execute(
            """SELECT j.id,j.state,j.attempts,j.created,j.finished,
            (SELECT COUNT(*) FROM messages m WHERE m.job_id=j.id) AS message_count,
            (SELECT MIN(received) FROM messages m WHERE m.job_id=j.id) AS first_received
            FROM jobs j ORDER BY j.id DESC LIMIT 100"""
        ).fetchall()
        return {
            "observed_at": time.time(),
            "pending": pending,
            "pending_receipts": [dict(row) for row in messages],
            "jobs": [dict(row) for row in jobs],
        }


def detail(store: Store, jid: int) -> dict | None:
    with store.tx() as db:
        job = db.execute(
            "SELECT id,state,attempts,created,finished,proposed FROM jobs WHERE id=?",
            (jid,),
        ).fetchone()
        if job is None:
            return None
        events = db.execute(
            """SELECT attempt,phase,ts,data FROM flow_events
            WHERE job_id=? ORDER BY id""",
            (jid,),
        ).fetchall()
        receipts = db.execute(
            "SELECT ts,received FROM messages WHERE job_id=? ORDER BY received",
            (jid,),
        ).fetchall()
        decisions = db.execute(
            "SELECT action,order_id,ts FROM audit WHERE job_id=? ORDER BY id",
            (jid,),
        ).fetchall()
        usage = db.execute(
            """SELECT model,input_tokens,output_tokens,ts FROM usage
            WHERE job_id=? ORDER BY id""",
            (jid,),
        ).fetchall()
        result = dict(job)
        result["proposed"] = json.loads(job["proposed"]) if job["proposed"] else None
        return {
            **result,
            "observed_at": time.time(),
            "receipts": [dict(row) for row in receipts],
            "events": [
                {
                    "attempt": row["attempt"],
                    "phase": row["phase"],
                    "ts": row["ts"],
                    "data": json.loads(row["data"]),
                }
                for row in events
            ],
            "decisions": [dict(row) for row in decisions],
            "usage": [dict(row) for row in usage],
        }
