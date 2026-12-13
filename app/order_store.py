"""Order persistence and review transitions within the caller's transaction."""

import json
import sqlite3
import time

from app.domain import Order
from app.order_context import open_order, review_gate, same_base


def check_revision(job: dict, revision: int | None) -> None:
    if revision != job["review_revision"] and (
        revision is not None or job["review_revision"] != 0
    ):
        raise ValueError("La revisión ha cambiado; vuelve a abrirla.")


def write_audit(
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


def apply_order(db: sqlite3.Connection, job: dict, order: Order, actor: str) -> None:
    current = open_order(db, job["customer"])
    if not same_base(job, current):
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
    write_audit(db, job["id"], oid, "apply", actor, snapshot)
    db.execute(
        "UPDATE jobs SET state='applied', proposed=?, review_options=NULL, finished=? WHERE id=?",
        (snapshot, now, job["id"]),
    )


def ignore_job(db: sqlite3.Connection, jid: int, actor: str, detail: str) -> None:
    db.execute(
        "UPDATE audio_messages SET media_id=NULL WHERE message_id IN "
        "(SELECT id FROM messages WHERE job_id=?)",
        (jid,),
    )
    db.execute(
        "UPDATE jobs SET state='ignored', review_options=NULL, finished=? WHERE id=?",
        (time.time(), jid),
    )
    write_audit(db, jid, None, "ignore", actor, detail)


def finish(
    db: sqlite3.Connection,
    job: dict,
    proposal: Order | None,
    issues: list[str],
    result: str,
    non_order: bool,
    auto: bool,
    review_options: dict[str, Order | None] | None = None,
) -> None:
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
        and review_gate(db, job)["state"] == "ready"
    )
    if auto and not issues and non_order:
        ignore_job(db, job["id"], "system", "non_order")
    elif auto and not issues and proposal:
        apply_order(db, job, proposal, "system")
    else:
        db.execute("UPDATE jobs SET state='review' WHERE id=?", (job["id"],))


def resolve(
    db: sqlite3.Connection,
    jid: int,
    order: Order | None,
    actor: str,
    new_order: bool = False,
    revision: int | None = None,
    scope: str | None = None,
) -> None:
    row = db.execute(
        "SELECT * FROM jobs WHERE id=? AND state='review'", (jid,)
    ).fetchone()
    if not row:
        raise ValueError("Review is no longer pending.")
    job = dict(row)
    check_revision(job, revision)
    gate = review_gate(db, job)
    if gate["state"] == "blocked":
        raise ValueError("Resuelve primero el lote anterior.")
    if order is None:
        ignore_job(db, jid, actor, "manual")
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
        current = open_order(db, job["customer"])
        job.update(
            base_order=current["id"] if current else None,
            base_version=current["version"] if current else None,
        )
    if new_order:
        current = open_order(db, job["customer"])
        if not current or not same_base(job, current) or not order.lines:
            raise ValueError("No matching open order to close.")
        close_order(db, current["id"], actor, jid, "new order")
        job.update(base_order=None, base_version=None)
    apply_order(db, job, order, actor)


def close_order(
    db: sqlite3.Connection, oid: int, actor: str, jid: int | None, detail: str
) -> None:
    db.execute(
        "UPDATE orders SET status='closed', version=version+1, updated=? WHERE id=?",
        (time.time(), oid),
    )
    write_audit(db, jid, oid, "close", actor, detail)


def close(db: sqlite3.Connection, oid: int, actor: str) -> None:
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
    close_order(db, oid, actor, None, "")


def reprocess(
    db: sqlite3.Connection, jid: int, revision: int | None, actor: str
) -> None:
    row = db.execute(
        "SELECT * FROM jobs WHERE id=? AND state='review'", (jid,)
    ).fetchone()
    if not row:
        raise ValueError("La revisión ya no está pendiente.")
    job = dict(row)
    check_revision(job, revision)
    if review_gate(db, job)["state"] == "blocked":
        raise ValueError("Resuelve primero el lote anterior.")
    db.execute(
        """UPDATE jobs SET state='queued',next_attempt=0,base_snapshot=NULL,
        context_job=NULL,proposed=NULL,review_options=NULL,issues=NULL,result=NULL,
        retry_baseline=attempts-audio_deferrals,
        review_revision=review_revision+1 WHERE id=?""",
        (jid,),
    )
    write_audit(db, jid, None, "reprocess", actor, "")


def export_rows(db: sqlite3.Connection, delivery: str | None) -> list[dict]:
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
