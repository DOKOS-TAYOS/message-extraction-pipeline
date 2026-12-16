"""Shared worker lifecycle tests, independent of domain processing."""

import threading

import pytest

from app.observability import Telemetry
from app.worker_runtime import run_worker_loop


class FakeStore:
    def __init__(self) -> None:
        self.recoveries = 0
        self.purges: list[int] = []

    def recover(self) -> None:
        self.recoveries += 1

    def purge_processed_text(self, days: int) -> int:
        self.purges.append(days)
        return 2


def test_recovery_retention_and_stopped_telemetry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop = threading.Event()
    store = FakeStore()
    telemetry = Telemetry()
    calls = 0
    waits: list[float] = []

    def wait(seconds: float) -> bool:
        waits.append(seconds)
        return stop.is_set()

    def process_next() -> bool:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ValueError("private message")
        stop.set()
        return True

    monkeypatch.setattr(stop, "wait", wait)
    run_worker_loop(
        store,
        stop,
        process_next,
        worker_interval=2,
        text_retention_days=7,
        telemetry=telemetry,
    )
    assert calls == 2
    assert waits == [5]
    assert store.recoveries == 1
    assert store.purges == [7]
    snapshot = telemetry.snapshot()
    assert snapshot["worker"] == "stopped"
    assert snapshot["events"]["worker_recovered"] == 1
    assert snapshot["events"]["retention_purge"] == 1
    assert snapshot["events"]["worker_error"] == 1
    assert "private message" not in str(snapshot)


def test_idle_wait_is_interruptible(monkeypatch: pytest.MonkeyPatch) -> None:
    stop = threading.Event()
    store = FakeStore()
    waits: list[float] = []

    def wait(seconds: float) -> bool:
        waits.append(seconds)
        stop.set()
        return True

    monkeypatch.setattr(stop, "wait", wait)
    run_worker_loop(
        store, stop, lambda: False, worker_interval=2.5, text_retention_days=0
    )
    assert waits == [2.5]
    assert store.recoveries == 0
    assert store.purges == []
