"""Durable time inbox and conservative persisted inference reservations."""

import math
import time
from dataclasses import dataclass, field
from datetime import date

from app.sources import Incoming
from app.time_catalog import TimeCatalog
from app.time_store import TimeStore
from app.time_task import TimeContext, TimeExtraction

MAX_ATTEMPTS = 3
MAX_PENDING = 1000


@dataclass(frozen=True)
class TimeJob:
    id: int
    attempts: int
    source: str = field(repr=False)
    message_id: str = field(repr=False)
    sender: str = field(repr=False)
    user_id: str = field(repr=False)
    text: str = field(repr=False)
    message_date: date


class TimeQueue:
    """Trusted local API; coordinate all calls in the single service process."""

    def __init__(self, store: TimeStore) -> None:
        self.store = store

    def enqueue(
        self, source: str, item: Incoming, day: date, catalog: TimeCatalog
    ) -> int:
        item = Incoming.model_validate(item.model_dump())
        if not item.text.strip() or len(item.text) > 4000 or type(day) is not date:
            raise ValueError("Invalid time message.")
        user = catalog.user_for_sender(source, item.sender)
        with self.store._tx(True) as db:
            row = db.execute(
                "SELECT * FROM time_jobs WHERE source=? AND message_id=?",
                (source, item.id),
            ).fetchone()
            if row is not None:
                if (
                    row["sender"],
                    row["user_id"],
                    row["timestamp"],
                    row["message_date"],
                ) != (item.sender, user, item.timestamp, day.isoformat()) or (
                    row["state"] in {"waiting", "running"} and row["text"] != item.text
                ):
                    raise ValueError("Conflicting time message identity.")
                return row["id"]
            if db.execute(
                "SELECT 1 FROM time_messages WHERE source=? AND message_id=?",
                (source, item.id),
            ).fetchone():
                raise ValueError("Time message was already staged.")
            if (
                db.execute(
                    "SELECT COUNT(*) FROM time_jobs WHERE state IN ('waiting','running')"
                ).fetchone()[0]
                >= MAX_PENDING
            ):
                raise ValueError("Time inbox is full.")
            cursor = db.execute(
                """INSERT INTO time_jobs
                (source,message_id,sender,user_id,timestamp,message_date,text,
                 state,attempts,next_at)
                VALUES(?,?,?,?,?,?,?,'waiting',0,?)""",
                (
                    source,
                    item.id,
                    item.sender,
                    user,
                    item.timestamp,
                    day.isoformat(),
                    item.text,
                    time.time(),
                ),
            )
            return cursor.lastrowid

    def claim(self, daily_calls: int) -> TimeJob | None:
        """Reserve an attempt before any provider call, including crash loss."""
        if type(daily_calls) is not int or not 1 <= daily_calls <= 10_000:
            raise ValueError("Invalid daily inference limit.")
        with self.store._tx(True) as db:
            now = time.time()
            day = int(now // 86400)
            row = db.execute(
                """SELECT * FROM time_jobs WHERE state='waiting'
                AND next_at<=? AND attempts<? ORDER BY next_at,id LIMIT 1""",
                (now, MAX_ATTEMPTS),
            ).fetchone()
            if row is None:
                return None
            used = db.execute(
                "SELECT reserved FROM time_call_budget WHERE utc_day=?", (day,)
            ).fetchone()
            if used is not None and used[0] >= daily_calls:
                return None
            db.execute(
                """INSERT INTO time_call_budget VALUES(?,1)
                ON CONFLICT(utc_day) DO UPDATE SET reserved=reserved+1""",
                (day,),
            )
            db.execute(
                "UPDATE time_jobs SET state='running',attempts=attempts+1 WHERE id=?",
                (row["id"],),
            )
            return TimeJob(
                row["id"],
                row["attempts"] + 1,
                row["source"],
                row["message_id"],
                row["sender"],
                row["user_id"],
                row["text"],
                date.fromisoformat(row["message_date"]),
            )

    def complete(
        self,
        job: TimeJob,
        context: TimeContext,
        result: TimeExtraction,
        catalog: TimeCatalog,
    ) -> int:
        """Atomically stage the review and remove the duplicate queue text."""
        if (
            context.source,
            context.sender,
            context.user_id,
            context.text,
            context.message_date,
        ) != (job.source, job.sender, job.user_id, job.text, job.message_date):
            raise ValueError("Conflicting time job context.")
        with self.store._tx(True) as db:
            row = db.execute(
                "SELECT * FROM time_jobs WHERE id=? AND state='running' AND attempts=?",
                (job.id, job.attempts),
            ).fetchone()
            if row is None:
                raise ValueError("Stale time job attempt.")
            if (
                row["source"],
                row["message_id"],
                row["sender"],
                row["user_id"],
                row["text"],
                row["message_date"],
            ) != (
                job.source,
                job.message_id,
                job.sender,
                job.user_id,
                job.text,
                job.message_date.isoformat(),
            ):
                raise ValueError("Conflicting persisted job identity.")
            batch = self.store._stage(db, job.message_id, context, result, catalog)
            db.execute(
                "UPDATE time_jobs SET state='done',text='',error='',batch_id=? WHERE id=?",
                (batch, job.id),
            )
            return batch

    def fail(self, job: TimeJob, code: str, *, retry_after: int | None = None) -> None:
        if code not in {"authorization", "invalid_input", "provider", "interrupted"}:
            raise ValueError("Invalid time job error code.")
        if retry_after is not None and (
            type(retry_after) is not int or not 0 <= retry_after <= 3600
        ):
            raise ValueError("Invalid time job retry delay.")
        retry = retry_after is not None and job.attempts < MAX_ATTEMPTS
        with self.store._tx(True) as db:
            updated = db.execute(
                """UPDATE time_jobs SET state=?,error=?,next_at=?,
                text=CASE WHEN ? THEN text ELSE '' END
                WHERE id=? AND state='running' AND attempts=?""",
                (
                    "waiting" if retry else "failed",
                    code,
                    time.time() + (retry_after or 0),
                    retry,
                    job.id,
                    job.attempts,
                ),
            )
            if updated.rowcount != 1:
                raise ValueError("Stale time job attempt.")

    def expire_waiting(self, cutoff: float, *, limit: int = 1000) -> int:
        """Explicit age limit on queued message timestamps; keep replay tombstones."""
        if (
            type(cutoff) not in (int, float)
            or not math.isfinite(cutoff)
            or not 0 <= cutoff <= time.time()
            or type(limit) is not int
            or not 1 <= limit <= 1000
        ):
            raise ValueError("Invalid queue retention cutoff or limit.")
        with self.store._tx(True) as db:
            updated = db.execute(
                """UPDATE time_jobs SET state='failed',text='',error='expired'
                WHERE id IN (SELECT id FROM time_jobs WHERE state='waiting'
                AND timestamp<? ORDER BY timestamp,id LIMIT ?)""",
                (cutoff, limit),
            )
            return updated.rowcount

    def recover(self) -> int:
        """Only at stopped-worker startup; a reserved attempt is never refunded."""
        with self.store._tx(True) as db:
            updated = db.execute(
                """UPDATE time_jobs SET
                state=CASE WHEN attempts<? THEN 'waiting' ELSE 'failed' END,
                text=CASE WHEN attempts<? THEN text ELSE '' END,
                next_at=?,error='interrupted' WHERE state='running'""",
                (MAX_ATTEMPTS, MAX_ATTEMPTS, time.time()),
            )
            return updated.rowcount
