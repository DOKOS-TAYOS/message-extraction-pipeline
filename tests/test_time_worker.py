"""Offline time ingress, retry, budget, authorization and recovery."""

import hashlib
import hmac
import json
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.providers import StructuredRequest
from app.sources import Incoming
from app.time_catalog_coordinator import CatalogCoordinator
from app.time_catalog_snapshot import (
    MANIFEST_FILENAME,
    load_time_snapshot,
    prepare_manifest,
)
from app.time_ingress import time_ingress_router
from app.time_queue import TimeQueue
from app.time_store import TimeStore
from app.time_worker import TimeWorker

FIXTURES = Path(__file__).parent / "fixtures" / "time_tracking"
SECRET = "synthetic-ingress-" * 3


def generation(root: Path, name: str, *, rebound: bool = False) -> str:
    directory = root / name
    shutil.copytree(FIXTURES, directory)
    if rebound:
        bindings = directory / "bindings.csv"
        bindings.write_text(
            bindings.read_text(encoding="utf-8").replace(
                "bridge,synthetic-a,U1", "bridge,synthetic-a,U2"
            ),
            encoding="utf-8",
        )
    (directory / MANIFEST_FILENAME).write_bytes(prepare_manifest(directory))
    fingerprint = load_time_snapshot(directory).fingerprint
    directory.rename(root / fingerprint)
    return fingerprint


def setup(tmp_path: Path) -> tuple[CatalogCoordinator, TimeQueue, str]:
    fingerprint = generation(tmp_path, "first")
    catalogs = CatalogCoordinator(tmp_path)
    catalogs.publish(fingerprint, expected=None)
    return catalogs, TimeQueue(TimeStore(tmp_path / "time.sqlite3")), fingerprint


def message(mid: str = "m1") -> Incoming:
    return Incoming(
        id=mid,
        sender="synthetic-a",
        text="Hoy 25 minutos informe",
        timestamp=int(time.time()),
    )


def enqueue(catalogs: CatalogCoordinator, queue: TimeQueue, item: Incoming) -> int:
    with catalogs.current() as snapshot:
        return queue.enqueue(
            "bridge",
            item,
            datetime.fromtimestamp(item.timestamp, UTC).date(),
            snapshot.catalog,
        )


class FakeProvider:
    def __init__(self, failures: int = 0) -> None:
        self.calls = 0
        self.failures = failures

    def generate(
        self, model: str, request: StructuredRequest
    ) -> tuple[BaseModel, dict]:
        self.calls += 1
        assert request.name == "time_reference_extraction"
        assert "synthetic-a" not in str(request.data)
        if self.calls <= self.failures:
            raise httpx.ReadTimeout("synthetic private error")
        if "durations" in request.data:
            candidates = request.data["candidates"]
            issue_refs = {
                candidate["issue_id"]: candidate["reference"]
                for candidate in candidates
            }
            duration_ref = request.data["durations"][0]["reference"]
            date_ref = request.data["dates"][0]["reference"]
            return (
                request.schema.model_validate(
                    {
                        "intent": "log",
                        "activities": [
                            {
                                "candidate": issue_refs.get("QS-1", "C01"),
                                "duration_ref": duration_ref,
                                "date_ref": date_ref,
                                "evidence": "25 minutos informe",
                            }
                        ],
                    }
                ),
                {},
            )
        return (
            request.schema.model_validate(
                {
                    "intent": "log",
                    "activities": [
                        {
                            "candidate": "C01",
                            "minutes": 25,
                            "work_date": request.data["message_date"],
                            "date_evidence": "Hoy",
                            "duration_evidence": "25 minutos",
                            "evidence": "25 minutos informe",
                        }
                    ],
                }
            ),
            {},
        )


def test_integrated_scope_guard_blocks_conflicting_candidate_through_worker(
    tmp_path: Path,
) -> None:
    catalogs, queue, _ = setup(tmp_path)
    item = message().model_copy(update={"text": "Hoy 25 minutos informe Qualcomm"})
    job = enqueue(catalogs, queue, item)
    provider = FakeProvider()
    worker = TimeWorker(queue, catalogs, provider, "mock", daily_calls=5)

    assert worker.run_once()
    assert provider.calls == 1
    assert state(queue, job)[:4] == ("done", 1, "", "")
    batch = state(queue, job)[4]
    with catalogs.current() as snapshot:
        review = queue.store.review(batch, snapshot.catalog)
        assert review.state == "review"
        assert review.extraction.activities[0].candidate is None
        assert review.validation.drafts == ()
        assert "unresolved_candidate" in review.validation.issues


def state(queue: TimeQueue, job: int) -> tuple:
    with closing(sqlite3.connect(queue.store.path)) as db:
        return db.execute(
            "SELECT state,attempts,text,error,batch_id FROM time_jobs WHERE id=?",
            (job,),
        ).fetchone()


def test_signed_ingress_and_manual_review(tmp_path: Path) -> None:
    catalogs, queue, _ = setup(tmp_path)
    app = FastAPI()
    app.include_router(
        time_ingress_router(queue, catalogs, secrets={"bridge": SECRET}, timezone=UTC)
    )
    body = message().model_dump_json().encode()
    signature = (
        "sha256="
        + hmac.new(
            SECRET.encode(), b"time-ingress-v1\nbridge\n" + body, hashlib.sha256
        ).hexdigest()
    )
    headers = {"Content-Type": "application/json", "X-Hub-Signature-256": signature}
    path = "/api/v1/time/ingress/bridge"
    with TestClient(app) as client:
        assert client.post(path, content=body).status_code == 401
        assert (
            client.post(path, content=body + b" ", headers=headers).status_code == 401
        )
        response = client.post(path, content=body, headers=headers)
        assert response.status_code == 202
        job = response.json()["job_id"]
        assert (
            client.post(path, content=body, headers=headers).json() == response.json()
        )
        changed = json.loads(body)
        changed["sender"] = "unknown"
        unauthorized = json.dumps(changed).encode()
        headers["X-Hub-Signature-256"] = (
            "sha256="
            + hmac.new(
                SECRET.encode(),
                b"time-ingress-v1\nbridge\n" + unauthorized,
                hashlib.sha256,
            ).hexdigest()
        )
        assert (
            client.post(path, content=unauthorized, headers=headers).status_code == 403
        )
    provider = FakeProvider()
    worker = TimeWorker(queue, catalogs, provider, "mock", daily_calls=5)
    assert worker.run_once()
    assert not worker.run_once() and provider.calls == 1
    assert state(queue, job)[:4] == ("done", 1, "", "")
    batch = state(queue, job)[4]
    with catalogs.current() as snapshot:
        review = queue.store.review(batch, snapshot.catalog)
        assert review.state == "review"
        assert review.validation.drafts[0].minutes == 25
        assert (
            queue.store.approved_entries(
                snapshot.catalog,
                "bridge",
                "synthetic-a",
                review.context.message_date,
                review.context.message_date,
            )
            == ()
        )


def test_persistent_budget_and_retry(tmp_path: Path) -> None:
    catalogs, queue, _ = setup(tmp_path)
    item = message()
    job = enqueue(catalogs, queue, item)
    assert enqueue(catalogs, queue, item) == job
    provider = FakeProvider(failures=1)
    worker = TimeWorker(queue, catalogs, provider, "mock", daily_calls=1, retry_delay=0)
    assert worker.run_once()
    assert state(queue, job)[:2] == ("waiting", 1)
    assert state(queue, job)[3] == "provider"
    reopened = TimeQueue(TimeStore(queue.store.path))
    blocked = TimeWorker(reopened, catalogs, provider, "mock", daily_calls=1)
    assert not blocked.run_once()
    assert provider.calls == 1
    resumed = TimeWorker(reopened, catalogs, provider, "mock", daily_calls=2)
    assert resumed.run_once()
    assert state(reopened, job)[:4] == ("done", 2, "", "")
    assert provider.calls == 2
    assert enqueue(catalogs, reopened, item) == job
    assert not resumed.run_once()


def test_recovery_caps_attempts_and_erases_failed_text(tmp_path: Path) -> None:
    catalogs, queue, _ = setup(tmp_path)
    job = enqueue(catalogs, queue, message())
    provider = FakeProvider()
    worker = TimeWorker(queue, catalogs, provider, "mock", daily_calls=5)
    for attempt in range(1, 4):
        claimed = queue.claim(5)
        assert claimed is not None and claimed.attempts == attempt
        assert worker.recover() == 1
    assert state(queue, job) == ("failed", 3, "", "interrupted", None)
    assert not worker.run_once()
    assert provider.calls == 0


def test_rebinding_prevents_provider_call(tmp_path: Path) -> None:
    catalogs, queue, first = setup(tmp_path)
    job = enqueue(catalogs, queue, message())
    second = generation(tmp_path, "second", rebound=True)
    catalogs.publish(second, expected=first)
    provider = FakeProvider()
    worker = TimeWorker(queue, catalogs, provider, "mock", daily_calls=5)
    assert worker.run_once()
    assert state(queue, job) == ("failed", 1, "", "authorization", None)
    assert provider.calls == 0


def test_migrate_version_two(tmp_path: Path) -> None:
    catalogs, queue, _ = setup(tmp_path)
    with closing(sqlite3.connect(queue.store.path)) as db:
        db.execute("DROP TABLE issue_drafts")
        db.execute("DROP TABLE time_call_budget")
        db.execute("DROP TABLE time_jobs")
        db.execute("PRAGMA user_version=2")
        db.commit()
    reopened = TimeQueue(TimeStore(queue.store.path))
    job = enqueue(catalogs, reopened, message())
    assert state(reopened, job)[:2] == ("waiting", 0)


def test_conflicting_pending_text_and_retry_exhaustion(tmp_path: Path) -> None:
    catalogs, queue, _ = setup(tmp_path)
    item = message()
    job = enqueue(catalogs, queue, item)
    changed = item.model_copy(update={"text": "Hoy 30 minutos informe"})
    with pytest.raises(ValueError, match="Conflicting"):
        enqueue(catalogs, queue, changed)
    provider = FakeProvider(failures=3)
    worker = TimeWorker(queue, catalogs, provider, "mock", daily_calls=5, retry_delay=0)
    for _ in range(3):
        assert worker.run_once()
    assert state(queue, job) == ("failed", 3, "", "provider", None)
    assert enqueue(catalogs, queue, item) == job
    assert not worker.run_once()
    assert provider.calls == 3


def test_expiration_preserves_tombstone_and_running_job(tmp_path: Path) -> None:
    catalogs, queue, _ = setup(tmp_path)
    old = message("old").model_copy(update={"timestamp": int(time.time()) - 86400})
    expired = enqueue(catalogs, queue, old)
    claimed = queue.claim(5)
    assert claimed is not None
    assert queue.expire_waiting(time.time()) == 0
    queue.recover()
    assert queue.expire_waiting(time.time()) == 1
    assert state(queue, expired) == ("failed", 1, "", "expired", None)
    assert enqueue(catalogs, queue, old) == expired
    assert queue.claim(5) is None


def test_isolated_lifecycle_recovers_and_stops(tmp_path: Path) -> None:
    catalogs, queue, _ = setup(tmp_path)
    job = enqueue(catalogs, queue, message())
    assert queue.claim(5) is not None
    stop = Event()

    class StoppingProvider(FakeProvider):
        def generate(
            self, model: str, request: StructuredRequest
        ) -> tuple[BaseModel, dict]:
            result = super().generate(model, request)
            stop.set()
            return result

    provider = StoppingProvider()
    worker = TimeWorker(queue, catalogs, provider, "mock", daily_calls=5)
    worker.run(stop)
    assert provider.calls == 1
    assert state(queue, job)[:4] == ("done", 2, "", "")
    worker.run(stop)
    assert provider.calls == 1
