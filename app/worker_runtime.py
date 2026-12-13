"""Shared worker lifecycle; domain processing stays in the caller."""

import logging
import threading
import time
from collections.abc import Callable
from typing import Protocol

from app.observability import Telemetry, failure_code

# Preserve the existing logger name for operators and log configuration.
log = logging.getLogger("app.worker")


class LifecycleStore(Protocol):
    def recover(self) -> None: ...

    def purge_processed_text(self, days: int) -> int: ...


def run_worker_loop(
    store: LifecycleStore,
    stop: threading.Event,
    process_next: Callable[[], bool],
    *,
    worker_interval: float,
    text_retention_days: int,
    telemetry: Telemetry | None = None,
) -> None:
    """Run one worker, preserving recovery, retention and interruptible waits."""
    recover = False
    next_purge = 0.0
    try:
        while not stop.is_set():
            try:
                if recover:
                    store.recover()
                    recover = False
                    if telemetry:
                        telemetry.event("worker_recovered")
                if telemetry:
                    telemetry.tick("idle")
                if text_retention_days and time.monotonic() >= next_purge:
                    next_purge = time.monotonic() + 86400
                    count = store.purge_processed_text(text_retention_days)
                    if telemetry:
                        telemetry.event("retention_purge", messages=count)
                if not process_next():
                    stop.wait(worker_interval)
            except Exception as exc:
                log.error("Worker error (%s)", type(exc).__name__)
                recover = True
                if telemetry:
                    telemetry.tick("degraded")
                    telemetry.event("worker_error", code=failure_code(exc))
                stop.wait(5)
    finally:
        if telemetry:
            telemetry.tick("stopped")
            telemetry.event("worker_stopped")
