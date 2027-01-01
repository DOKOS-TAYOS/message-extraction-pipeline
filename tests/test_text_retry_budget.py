"""Offline SQLite regression for deferred text job budget checks."""

import sqlite3
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from app.inbox import claim_next
from app.inference_store import (
    TextRetryBudget,
    budget_available,
    defer_inference,
    reserve_call,
)
from app.recovery import InferenceFailure


class TestTextRetryBudget(unittest.TestCase):
    def setUp(self) -> None:
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            """
            CREATE TABLE jobs(id INTEGER PRIMARY KEY, customer TEXT, state TEXT,
                attempts INTEGER DEFAULT 0, next_attempt REAL DEFAULT 0,
                retry_baseline INTEGER DEFAULT 0, audio_claim_attempt INTEGER DEFAULT 0,
                created REAL);
            CREATE TABLE messages(id TEXT, customer TEXT, text TEXT, ts INTEGER,
                received REAL, job_id INTEGER);
            CREATE TABLE audio_messages(message_id TEXT, media_id TEXT);
            CREATE TABLE inference_pause(id INTEGER PRIMARY KEY, category TEXT,
                code TEXT, since REAL, last_failure_at REAL, next_retry_at REAL,
                failures INTEGER);
            CREATE TABLE inference_calls(day TEXT PRIMARY KEY, calls INTEGER);
            CREATE TABLE usage(input_tokens INTEGER, output_tokens INTEGER, ts REAL);
            INSERT INTO messages VALUES('a','fixture','2 kg patata',1,1,NULL);
            """
        )
        self.now = datetime(2026, 12, 31, 23, 55, tzinfo=timezone.utc)
        self.policy = TextRetryBudget(1, 1, 0, 0, 100, 60)

    def claim(self, seconds: int, policy: TextRetryBudget | None) -> dict | None:
        with self.db:
            return claim_next(
                self.db,
                (self.now + timedelta(seconds=seconds)).timestamp(),
                0,
                0,
                20,
                capture_context=lambda db, jid, customer: None,
                needs_recapture=lambda job: False,
                retry_budget=policy,
            )

    def defer(self, job: dict, category: str = "unavailable") -> None:
        with self.db:
            defer_inference(
                self.db,
                job,
                InferenceFailure(category, "fixture"),
                now=self.now.timestamp(),
                transient_seconds=30,
                maximum_seconds=900,
                action_seconds=900,
            )

    def snapshot(self, table: str) -> dict:
        if table == "jobs":
            row = self.db.execute("SELECT * FROM jobs").fetchone()
        else:
            row = self.db.execute("SELECT * FROM inference_pause").fetchone()
        return dict(row)

    def denied(self, policy: TextRetryBudget, category: str = "unavailable") -> None:
        first = self.claim(0, policy)
        assert first is not None
        self.defer(first, category)
        job = self.snapshot("jobs")
        initial = self.snapshot("inference_pause")
        first_due = int(initial["next_retry_at"] - self.now.timestamp())
        for seconds in (first_due, first_due + 1, first_due + 60):
            self.assertIsNone(self.claim(seconds, policy))
            self.assertEqual(self.snapshot("jobs"), job)
            pause = self.snapshot("inference_pause")
            self.assertEqual(
                {k: v for k, v in pause.items() if k != "next_retry_at"},
                {k: v for k, v in initial.items() if k != "next_retry_at"},
            )
        resumed = self.claim(300, policy)
        assert resumed is not None
        self.assertEqual(resumed["attempts"], 2)

    def test_call_budget_and_calendar_rollover(self) -> None:
        self.assertTrue(reserve_call(self.db, self.now, 1, 1, 0, 0))
        self.denied(self.policy)
        self.assertEqual(
            self.db.execute("SELECT SUM(calls) FROM inference_calls").fetchone()[0], 1
        )
        self.assertTrue(
            reserve_call(self.db, self.now + timedelta(seconds=300), 1, 1, 0, 0)
        )

    def test_tokens_daily_and_monthly(self) -> None:
        self.db.execute("INSERT INTO usage VALUES(5,5,?)", (self.now.timestamp(),))
        self.denied(TextRetryBudget(0, 0, 10, 10, 100, 60), "budget")
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM inference_calls").fetchone()[0], 0
        )

    def test_manual_threshold_and_pending_audio_are_exempt(self) -> None:
        self.assertTrue(reserve_call(self.db, self.now, 1, 1, 0, 0))
        first = self.claim(0, self.policy)
        assert first is not None
        self.defer(first)
        self.db.execute("UPDATE messages SET text='á' WHERE id='a'")
        self.db.execute(
            "INSERT INTO messages VALUES('b','fixture','é',2,2,?)", (first["id"],)
        )
        self.assertIsNone(self.claim(30, replace(self.policy, max_chars=3)))
        self.assertIsNotNone(self.claim(90, replace(self.policy, max_chars=2)))
        self.db.execute("UPDATE jobs SET state='queued'")
        self.db.execute("INSERT INTO audio_messages VALUES('a','pending')")
        self.assertIsNotNone(self.claim(90, self.policy))

    def test_check_does_not_clear_pause_or_reserve(self) -> None:
        self.db.execute(
            "INSERT INTO inference_pause VALUES(1,'budget','fixture',0,0,0,1)"
        )
        self.assertTrue(budget_available(self.db, self.now, 1, 1, 0, 0))
        self.assertEqual(self.snapshot("inference_pause")["category"], "budget")
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM inference_calls").fetchone()[0], 0
        )
