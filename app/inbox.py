"""Select message batches without order state or opening a transaction."""

import sqlite3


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
