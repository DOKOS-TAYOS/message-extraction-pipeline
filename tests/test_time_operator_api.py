"""Offline authenticated operator and serialized catalog integration."""

import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Event

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.time_catalog_coordinator import CatalogCoordinator
from app.time_catalog_snapshot import (
    MANIFEST_FILENAME,
    load_time_snapshot,
    prepare_manifest,
)
from app.time_operator_api import time_operator_router
from app.time_store import TimeStore
from app.time_task import TimeExtraction, build_time_request

FIXTURES = Path(__file__).parent / "fixtures" / "time_tracking"
DAY = date(2026, 12, 13)
TOKEN = "synthetic-" * 4
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
PREFIX = "/api/v1/time/reviews"


def generation(root: Path, name: str, *, rebound: bool = False) -> str:
    directory = root / name
    shutil.copytree(FIXTURES, directory)
    if rebound:
        bindings = directory / "bindings.csv"
        content = bindings.read_text(encoding="utf-8")
        bindings.write_text(
            content.replace("bridge,synthetic-a,U1", "bridge,synthetic-a,U2"),
            encoding="utf-8",
        )
    (directory / MANIFEST_FILENAME).write_bytes(prepare_manifest(directory))
    fingerprint = load_time_snapshot(directory).fingerprint
    directory.rename(root / fingerprint)
    return fingerprint


def setup(tmp_path: Path) -> tuple[CatalogCoordinator, TimeStore, str, int]:
    fingerprint = generation(tmp_path, "first")
    catalogs = CatalogCoordinator(tmp_path)
    catalogs.publish(fingerprint, expected=None)
    store = TimeStore(tmp_path / "time.sqlite3")
    with catalogs.current() as snapshot:
        context, _ = build_time_request(
            snapshot.catalog, "bridge", "synthetic-a", "Hoy 25 minutos informe", DAY
        )
        result = TimeExtraction.model_validate(
            {
                "intent": "log",
                "activities": [
                    {
                        "candidate": "C01",
                        "minutes": 25,
                        "work_date": DAY.isoformat(),
                        "date_evidence": "Hoy",
                        "duration_evidence": "25 minutos",
                        "evidence": "25 minutos informe",
                    }
                ],
            }
        )
        batch = store.stage("m1", context, result, snapshot.catalog)
    return catalogs, store, fingerprint, batch


def test_catalog_publication_serializes(tmp_path: Path) -> None:
    catalogs, _, first, _ = setup(tmp_path)
    second = generation(tmp_path, "second", rebound=True)
    started = Event()
    finished = Event()

    def publish() -> None:
        started.set()
        catalogs.publish(second, expected=first)
        finished.set()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with catalogs.current(first) as snapshot:
            future = pool.submit(publish)
            assert started.wait(5)
            assert not finished.is_set()
            assert snapshot.catalog.user_for_sender("bridge", "synthetic-a") == "U1"
        future.result(timeout=5)
    with catalogs.current(second) as snapshot:
        assert snapshot.catalog.user_for_sender("bridge", "synthetic-a") == "U2"
    with pytest.raises(ValueError, match="Stale"):
        catalogs.publish(first, expected=first)
    with pytest.raises(ValueError, match="Stale"):
        with catalogs.current(first):
            pass


def test_operator_requires_auth_and_explicit_review(tmp_path: Path) -> None:
    catalogs, store, fingerprint, batch = setup(tmp_path)
    app = FastAPI()
    app.include_router(time_operator_router(store, catalogs, token=TOKEN, actor="op"))
    with TestClient(app) as client:
        path = f"{PREFIX}/{batch}"
        payload = {"action": "approve", "revision": 0, "fingerprint": fingerprint}
        assert client.get(path).status_code == 401
        assert client.post(path + "/resolve", json=payload).status_code == 401
        listed = client.get(PREFIX, headers=HEADERS)
        assert listed.json()["items"] == [{"id": batch, "revision": 0, "user_id": "U1"}]
        detail = client.get(path, headers=HEADERS)
        assert detail.headers["cache-control"] == "no-store"
        assert detail.json()["text"] == "Hoy 25 minutos informe"
        assert "sender" not in detail.json()
        forged = payload | {"actor": "another"}
        assert (
            client.post(path + "/resolve", json=forged, headers=HEADERS).status_code
            == 422
        )
        assert (
            client.post(
                path + "/resolve",
                content=b"x" * 100_001,
                headers=HEADERS | {"Content-Type": "application/json"},
            ).status_code
            == 413
        )
        revised = {
            "action": "revise",
            "revision": 0,
            "fingerprint": fingerprint,
            "extraction": detail.json()["extraction"],
        }
        response = client.post(path + "/resolve", json=revised, headers=HEADERS)
        assert response.json() == {"state": "review", "revision": 1}
        stale = client.post(path + "/resolve", json=payload, headers=HEADERS)
        assert stale.status_code == 409
        payload["revision"] = 1
        approved = client.post(path + "/resolve", json=payload, headers=HEADERS)
        assert approved.status_code == 200
        assert approved.json()["entries"][0]["minutes"] == 25
        retry = client.post(path + "/resolve", json=payload, headers=HEADERS)
        assert retry.json() == approved.json()


def test_rebinding_blocks_review_and_mutations(tmp_path: Path) -> None:
    catalogs, store, first, batch = setup(tmp_path)
    app = FastAPI()
    app.include_router(time_operator_router(store, catalogs, token=TOKEN, actor="op"))
    second = generation(tmp_path, "second", rebound=True)
    catalogs.publish(second, expected=first)
    with TestClient(app) as client:
        path = f"{PREFIX}/{batch}"
        assert client.get(PREFIX, headers=HEADERS).json()["items"] == []
        assert client.get(path, headers=HEADERS).status_code == 403
        payload = {"action": "approve", "revision": 0, "fingerprint": first}
        stale = client.post(path + "/resolve", json=payload, headers=HEADERS)
        assert stale.status_code == 409
        payload["fingerprint"] = second
        denied = client.post(path + "/resolve", json=payload, headers=HEADERS)
        assert denied.status_code == 403
        payload["action"] = "reject"
        denied = client.post(path + "/resolve", json=payload, headers=HEADERS)
        assert denied.status_code == 403
    with catalogs.current() as snapshot:
        assert store.pending_reviews(snapshot.catalog)[0] == []


def test_invalid_generation_fails_closed(tmp_path: Path) -> None:
    catalogs, _, fingerprint, _ = setup(tmp_path)
    (tmp_path / fingerprint / "assignments.csv").write_bytes(b"invalid")
    with pytest.raises(ValueError, match="manifest"):
        with catalogs.current():
            pass


def test_authenticated_export_and_correction(tmp_path: Path) -> None:
    catalogs, store, fingerprint, batch = setup(tmp_path)
    with catalogs.current() as snapshot:
        entry = store.approve(batch, 0, snapshot.catalog, actor="op")[0]
    app = FastAPI()
    app.include_router(time_operator_router(store, catalogs, token=TOKEN, actor="op"))
    export_path = "/api/v1/time/exports"
    path = f"/api/v1/time/entries/{entry.id}/correction"
    payload = {
        "source": "bridge",
        "sender": "synthetic-a",
        "period_id": "S1",
        "fingerprint": fingerprint,
        "format": "entries",
    }
    correction = {
        "revision": 0,
        "fingerprint": fingerprint,
        "reason": "Synthetic correction",
        "issue_id": entry.issue_id,
        "work_date": DAY.isoformat(),
        "minutes": 35,
    }
    with TestClient(app) as client:
        assert client.post(export_path, json=payload).status_code == 401
        assert client.get(path).status_code == 401
        assert client.post(path, json=correction).status_code == 401
        initial = client.post(export_path, json=payload, headers=HEADERS)
        assert initial.status_code == 200
        assert initial.headers["x-time-total-minutes"] == "25"
        assert initial.headers["cache-control"] == "no-store"
        assert client.get(path, headers=HEADERS).json()["revision"] == 0
        changed = client.post(path, json=correction, headers=HEADERS)
        assert changed.status_code == 200
        assert changed.json()["revision"] == 1
        assert (
            client.post(path, json=correction, headers=HEADERS).json()
            == changed.json()
        )
        matrix = client.post(
            export_path, json=payload | {"format": "matrix"}, headers=HEADERS
        )
        assert matrix.headers["x-time-total-minutes"] == "35"
        correction.update(revision=1, issue_id=None, work_date=None, minutes=None)
        assert client.post(path, json=correction, headers=HEADERS).status_code == 200
        assert client.get(path, headers=HEADERS).json()["void"] is True
        empty = client.post(export_path, json=payload, headers=HEADERS)
        assert empty.headers["x-time-total-minutes"] == "0"
        second = generation(tmp_path, "second", rebound=True)
        catalogs.publish(second, expected=fingerprint)
        assert client.get(path, headers=HEADERS).status_code == 403
        stale = client.post(export_path, json=payload, headers=HEADERS)
        assert stale.status_code == 409
        denied = client.post(
            path,
            json=correction | {"fingerprint": second},
            headers=HEADERS,
        )
        assert denied.status_code == 403
