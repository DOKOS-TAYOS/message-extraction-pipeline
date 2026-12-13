"""Order-specific snapshot capture and review consistency rules."""

import sqlite3

from app.domain import Order


def open_order(db: sqlite3.Connection, customer: str) -> sqlite3.Row | None:
    return db.execute(
        "SELECT * FROM orders WHERE customer=? AND status='open'", (customer,)
    ).fetchone()


def same_base(job: dict, current: sqlite3.Row | None) -> bool:
    return job["base_order"] == (current["id"] if current else None) and job[
        "base_version"
    ] == (current["version"] if current else None)


def canonical_snapshot(value: str | None) -> str:
    if value:
        order = Order.model_validate_json(value)
        if order.lines:
            return order.model_dump_json()
    return "null"


def capture(db: sqlite3.Connection, jid: int, customer: str) -> None:
    current = open_order(db, customer)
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
            canonical_snapshot(snapshot),
            previous["id"] if previous else None,
            jid,
        ),
    )


def needs_recapture(job: sqlite3.Row) -> bool:
    """Only explicit reprocessing clears a captured order context."""
    return job["base_snapshot"] is None and bool(job["review_revision"])


def context(db: sqlite3.Connection, job: dict) -> tuple[Order | None, list[dict]]:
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


def review_gate(db: sqlite3.Connection, job: dict) -> dict:
    earlier = db.execute(
        """SELECT id FROM jobs WHERE customer=? AND id<?
        AND state IN ('queued','processing','review') ORDER BY id LIMIT 1""",
        (job["customer"], job["id"]),
    ).fetchone()
    if earlier:
        return {"state": "blocked", "earlier_job": earlier["id"]}
    current = open_order(db, job["customer"])
    predecessor = job.get("context_job")
    if predecessor is not None:
        previous = db.execute(
            "SELECT state FROM jobs WHERE id=?", (predecessor,)
        ).fetchone()
        actual = canonical_snapshot(current["snapshot"] if current else None)
        if (
            previous is None
            or previous["state"] != "applied"
            or actual != job["base_snapshot"]
        ):
            return {"state": "stale", "earlier_job": predecessor}
    elif not same_base(job, current):
        return {"state": "stale", "earlier_job": None}
    return {"state": "ready", "earlier_job": None}
