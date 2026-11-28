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


def overview(store: Store, debounce: int | None = None) -> dict:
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
            (SELECT MIN(received) FROM messages m WHERE m.job_id=j.id) AS first_received,
            (SELECT phase FROM flow_events e WHERE e.job_id=j.id AND e.attempt=j.attempts
            ORDER BY e.id DESC LIMIT 1) AS latest_phase,
            (SELECT MAX(ts) FROM flow_events e WHERE e.job_id=j.id) AS last_event
            FROM jobs j ORDER BY j.id DESC LIMIT 100"""
        ).fetchall()
        return {
            "observed_at": time.time(),
            "debounce_seconds": debounce,
            "metrics": {
                "active_jobs": db.execute(
                    "SELECT COUNT(*) FROM jobs WHERE state IN ('queued','processing')"
                ).fetchone()[0],
                "processing_messages": db.execute(
                    """SELECT COUNT(*) FROM messages m JOIN jobs j ON m.job_id=j.id
                    WHERE j.state='processing'"""
                ).fetchone()[0],
                "review_jobs": db.execute(
                    "SELECT COUNT(*) FROM jobs WHERE state='review'"
                ).fetchone()[0],
                "recent_failures": db.execute(
                    "SELECT COUNT(*) FROM flow_events WHERE phase='failed' AND ts>=?",
                    (time.time() - 86400,),
                ).fetchone()[0],
                "mean_model_seconds": db.execute(
                    """SELECT AVG(json_extract(data,'$.seconds')) FROM flow_events
                    WHERE phase='model_returned' AND ts>=?""",
                    (time.time() - 86400,),
                ).fetchone()[0],
            },
            "pending": pending,
            "pending_receipts": [dict(row) for row in messages],
            "jobs": [dict(row) for row in jobs],
        }


def detail(store: Store, jid: int) -> dict | None:
    with store.tx() as db:
        job = db.execute(
            "SELECT * FROM jobs WHERE id=?",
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
            "SELECT action,order_id,ts,actor FROM audit WHERE job_id=? ORDER BY id",
            (jid,),
        ).fetchall()
        usage = db.execute(
            """SELECT model,input_tokens,output_tokens,ts FROM usage
            WHERE job_id=? ORDER BY id""",
            (jid,),
        ).fetchall()
        result = {
            key: job[key]
            for key in ("id", "state", "attempts", "created", "finished", "context_job")
        }
        result["proposed"] = json.loads(job["proposed"]) if job["proposed"] else None
        event_list = [
            {
                "attempt": row["attempt"],
                "phase": row["phase"],
                "ts": row["ts"],
                "data": json.loads(row["data"]),
            }
            for row in events
        ]
        decision_list = [
            {
                "action": row["action"],
                "order_id": row["order_id"],
                "ts": row["ts"],
                "manual": row["actor"] != "system",
            }
            for row in decisions
        ]
        result["gate"] = (
            store._review_gate(db, dict(job)) if job["state"] == "review" else None
        )
        result["stages"] = stages(result, event_list, decision_list, bool(receipts))
        return {
            **result,
            "observed_at": time.time(),
            "receipts": [dict(row) for row in receipts],
            "events": event_list,
            "decisions": decision_list,
            "usage": [dict(row) for row in usage],
        }


def stages(job: dict, events: list[dict], decisions: list[dict], received: bool) -> list[dict]:
    """Map observations, not inferred progress percentages, to eight visual nodes."""
    keys = (
        "receipt", "batch", "privacy", "model", "response", "local",
        "validation", "review", "result",
    )
    current = [event for event in events if event["attempt"] == job["attempts"]]
    role = "fallback" if any(e["data"].get("role") == "fallback" for e in current) else "primary"
    phases = {
        event["phase"]: event for event in current
        if event["data"].get("role") == role
    }
    state = job["state"]
    completed = state in {"applied", "ignored"}
    nodes = {key: {"key": key, "status": "pending", "ts": None} for key in keys}

    def set_node(key: str, status: str, phase: str | None = None) -> None:
        nodes[key]["status"] = status
        if phase and phase in phases:
            nodes[key]["ts"] = phases[phase]["ts"]

    if received:
        set_node("receipt", "done")
    if job["attempts"]:
        set_node("batch", "done")
    for key, phase in (
        ("privacy", "masked"), ("model", "model_started"),
        ("response", "model_returned"), ("local", "locally_processed"),
        ("validation", "validation_finished"),
    ):
        if phase in phases:
            set_node(key, "done", phase)
        elif not current and state != "queued":
            set_node(key, "unknown")
    if "model_started" in phases and "model_returned" not in phases:
        set_node("model", "active", "model_started")
    if "model_skipped" in phases:
        for key in ("privacy", "model", "response", "local", "validation"):
            set_node(key, "skipped", "model_skipped")
    if "validation_started" in phases and "validation_finished" not in phases:
        set_node("validation", "active", "validation_started")
    if "failed" in phases:
        failed = next(
            (key for key in keys[2:7] if nodes[key]["status"] in {"active", "pending"}),
            "result",
        )
        set_node(failed, "error", "failed")
    elif state == "processing":
        for key in keys[2:7]:
            if nodes[key]["status"] == "pending":
                if not any(node["status"] == "active" for node in nodes.values()):
                    set_node(key, "active")
                break
    if state == "review":
        set_node("review", "active")
    if completed:
        manual = any(d["manual"] and d["action"] in {"apply", "ignore"} for d in decisions)
        set_node("review", "done" if manual else "skipped" if decisions else "unknown")
        set_node("result", "done")
        nodes["result"]["ts"] = job["finished"]
    return list(nodes.values())
