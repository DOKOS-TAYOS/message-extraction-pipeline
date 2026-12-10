"""Bounded process telemetry; no customer data, paths or exception bodies."""

import json
import logging
import sqlite3
import threading
import time
from collections import Counter, deque
from datetime import datetime, timezone
from typing import Any

import httpx

log = logging.getLogger("uvicorn.error")
STALE_SECONDS = 180


def failure_code(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"http_{exc.response.status_code}"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.RequestError):
        return "network"
    if isinstance(exc, sqlite3.Error):
        return "database_error"
    return "processing_error"


class Telemetry:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.started = time.monotonic()
        self.heartbeat: float | None = None
        self.heartbeat_timeout = STALE_SECONDS
        self.worker = "disabled"
        self.provider = "unknown"
        self.provider_at: float | None = None
        self.counters: Counter = Counter()
        self.recent: deque = deque(maxlen=50)

    def event(self, event: str, **fields: Any) -> None:
        record = {
            "ts": round(time.time(), 3),
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "event": event,
            **fields,
        }
        with self.lock:
            self.counters[event] += 1
            if event == "ingest":
                self.counters["messages_received"] += fields["received"]
                self.counters["messages_accepted"] += fields["accepted"]
            self.recent.append(record)
            if event in {"provider_ok", "provider_error"}:
                self.provider = "last_ok" if event == "provider_ok" else "last_error"
                self.provider_at = record["ts"]
        log.info("%s", json.dumps(record, ensure_ascii=True))

    def tick(self, state: str, *, timeout_seconds: int = STALE_SECONDS) -> None:
        with self.lock:
            self.worker = state
            self.heartbeat = time.monotonic()
            self.heartbeat_timeout = max(STALE_SECONDS, timeout_seconds)

    def snapshot(self) -> dict:
        with self.lock:
            age = (
                round(time.monotonic() - self.heartbeat, 2)
                if self.heartbeat is not None
                else None
            )
            return {
                "uptime_seconds": round(time.monotonic() - self.started, 2),
                "worker": self.worker,
                "heartbeat_age_seconds": age,
                "worker_ready": self.worker in {"idle", "processing"}
                and age is not None
                and age < self.heartbeat_timeout,
                "provider": self.provider,
                "provider_observed_at": self.provider_at,
                "events": dict(self.counters),
                "recent": list(self.recent),
            }
