"""Bounded process telemetry; no customer data, paths or exception bodies."""

import json
import logging
import threading
import time
from collections import Counter, deque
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
    return "processing_error"


class Telemetry:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.started = time.monotonic()
        self.heartbeat: float | None = None
        self.worker = "disabled"
        self.provider = "unknown"
        self.provider_at: float | None = None
        self.counters: Counter = Counter()
        self.recent: deque = deque(maxlen=50)

    def event(self, event: str, **fields: Any) -> None:
        record = {"ts": round(time.time(), 3), "event": event, **fields}
        with self.lock:
            self.counters[event] += 1
            self.recent.append(record)
            if event in {"provider_ok", "provider_error"}:
                self.provider = "last_ok" if event == "provider_ok" else "last_error"
                self.provider_at = record["ts"]
        log.info("%s", json.dumps(record, ensure_ascii=True))

    def tick(self, state: str) -> None:
        with self.lock:
            self.worker = state
            self.heartbeat = time.monotonic()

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
                and age < STALE_SECONDS,
                "provider": self.provider,
                "provider_observed_at": self.provider_at,
                "events": dict(self.counters),
                "recent": list(self.recent),
            }
