"""Select message batches without order state or opening a transaction."""

import sqlite3
from collections.abc import Callable


def select_next_batch(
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


def claim_next(
    db: sqlite3.Connection,
    now: float,
    debounce: int,
    max_wait: int,
    max_messages: int,
    *,
    capture_context: Callable[[sqlite3.Connection, int, str], None],
    needs_recapture: Callable[[sqlite3.Row], bool],
    select_batch: Callable[
        [sqlite3.Connection, float, int, int, int], tuple[str, list[str]] | None
    ] = select_next_batch,
) -> dict | None:
    """Claim a job and capture context within the caller's write transaction."""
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
        if needs_recapture(job):
            capture_context(db, jid, job["customer"])
    else:
        batch = select_batch(db, now, debounce, max_wait, max_messages)
        if batch is None:
            return None
        customer, ids = batch
        jid = db.execute(
            "INSERT INTO jobs(customer,state,created) VALUES(?,'queued',?)",
            (customer, now),
        ).lastrowid
        capture_context(db, jid, customer)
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
