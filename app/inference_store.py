"""Inference accounting and recovery SQL; the caller owns each transaction."""

import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from app.recovery import InferenceFailure, retry_delay


def budget_available(
    db: sqlite3.Connection,
    now: datetime,
    daily_calls: int,
    monthly_calls: int,
    daily_tokens: int,
    monthly_tokens: int,
) -> bool:
    """Check UTC budgets without consuming a reservation or changing the pause."""
    day = now.date().isoformat()
    month = day[:7] + "-01"
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = day_start.replace(day=1)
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
    return True


def reserve_call(
    db: sqlite3.Connection,
    now: datetime,
    daily_calls: int,
    monthly_calls: int,
    daily_tokens: int,
    monthly_tokens: int,
) -> bool:
    """Check UTC budgets and reserve one attempted call atomically."""
    if not budget_available(
        db, now, daily_calls, monthly_calls, daily_tokens, monthly_tokens
    ):
        return False
    day = now.date().isoformat()
    db.execute(
        """INSERT INTO inference_calls(day,calls) VALUES(?,1)
        ON CONFLICT(day) DO UPDATE SET calls=calls+1""",
        (day,),
    )
    # A local budget pause is resolved by a successful reservation,
    # even if the subsequent model request fails for another reason.
    db.execute("DELETE FROM inference_pause WHERE category='budget'")
    return True


@dataclass(frozen=True)
class TextRetryBudget:
    daily_calls: int
    monthly_calls: int
    daily_tokens: int
    monthly_tokens: int
    max_chars: int
    check_seconds: int

    def allows_retry(
        self, db: sqlite3.Connection, job: sqlite3.Row, now: float
    ) -> bool:
        """Postpone a deferred text-only retry without fabricating a new failure."""
        if not job["retry_baseline"] or budget_available(
            db,
            datetime.fromtimestamp(now, timezone.utc),
            self.daily_calls,
            self.monthly_calls,
            self.daily_tokens,
            self.monthly_tokens,
        ):
            return True
        if db.execute(
            """SELECT 1 FROM audio_messages a JOIN messages m ON m.id=a.message_id
            WHERE m.job_id=? AND a.media_id IS NOT NULL LIMIT 1""",
            (job["id"],),
        ).fetchone():
            # Pending transcription has its own execution and reservation policy.
            return True
        texts = db.execute(
            "SELECT text FROM messages WHERE job_id=? ORDER BY ts,received,id",
            (job["id"],),
        )
        # prepare_messages leaves text unchanged. Match the worker's joined
        # source threshold, including separators and Unicode characters.
        if len("\n".join(row["text"] for row in texts)) > self.max_chars:
            return True  # Manual review must remain possible.
        db.execute(
            "UPDATE inference_pause SET next_retry_at=? WHERE id=1",
            (now + self.check_seconds,),
        )
        return False


def usage_counts(usage: dict) -> tuple[int, int]:
    counts = tuple(usage.get(key, 0) for key in ("input_tokens", "output_tokens"))
    if any(type(n) is not int or not 0 <= n <= 2**31 - 1 for n in counts):
        raise ValueError("Invalid inference usage counters")
    return counts[0], counts[1]


def record_usage(
    db: sqlite3.Connection, jid: int, model: str, counts: tuple[int, int]
) -> None:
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


def defer_inference(
    db: sqlite3.Connection,
    job: dict,
    failure: InferenceFailure,
    *,
    now: float,
    transient_seconds: int,
    maximum_seconds: int,
    action_seconds: int,
) -> dict:
    """Retain the claimed job and suspend new claims in the same transaction."""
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


def clear_pause(db: sqlite3.Connection) -> bool:
    return db.execute("DELETE FROM inference_pause WHERE id=1").rowcount == 1


def pause_status(db: sqlite3.Connection) -> dict | None:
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
