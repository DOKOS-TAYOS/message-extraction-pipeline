"""Supervised module integration and owned evaluator deadline, offline."""

import hashlib
import hmac
import json
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.pilot_app import create_pilot_app
from app.settings import Settings
from scripts.evaluation_supervisor import remaining_call_seconds, supervise
from tests.test_module_pilot import prepare
from tests.test_time_worker import FakeProvider, message

TOKEN = "synthetic-operator-" * 3
SECRET = "synthetic-ingress-" * 3
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def test_time_pilot_lifecycle(tmp_path: Path) -> None:
    prepare(tmp_path)
    settings = Settings(
        data=tmp_path,
        module="time_tracking",
        output_format="csv",
        ai_daily_call_limit=5,
        worker_interval=0.1,
    )
    provider = FakeProvider()
    app = create_pilot_app(
        settings, token=TOKEN, actor="op", provider=provider, secrets={"bridge": SECRET}
    )
    body = message().model_dump_json().encode()
    signature = hmac.new(
        SECRET.encode(), b"time-ingress-v1\nbridge\n" + body, hashlib.sha256
    ).hexdigest()
    with TestClient(app) as client:
        assert client.get("/health").json() == {"module": "time_tracking"}
        assert client.get("/api/v1/reports/catalog", headers=HEADERS).status_code == 404
        response = client.post(
            "/api/v1/time/ingress/bridge",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": "sha256=" + signature,
            },
        )
        assert response.status_code == 202
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            review = client.get("/api/v1/time/reviews", headers=HEADERS).json()
            if review["items"]:
                break
            time.sleep(0.05)
        assert len(review["items"]) == 1
        assert provider.calls == 1
    assert {p.name for p in tmp_path.glob("*.sqlite3")} == {"time_tracking.sqlite3"}


def test_report_pilot_review_and_export(tmp_path: Path) -> None:
    prepare(tmp_path)
    app = create_pilot_app(
        Settings(data=tmp_path, module="work_reports", output_format="json"),
        token=TOKEN,
        actor="op",
    )
    with TestClient(app) as client:
        root = "/api/v1/reports"
        assert client.get(root + "/catalog").status_code == 401
        fingerprint = client.get(root + "/catalog", headers=HEADERS).json()[
            "fingerprint"
        ]
        item = message().model_copy(update={"text": "Revisé el informe"})
        data = {
            "source": "bridge",
            "message": item.model_dump(),
            "issue_id": "QS-1",
            "fingerprint": fingerprint,
            "extraction": {
                "facts": [{"line": 1, "kind": "activity", "evidence": item.text}]
            },
        }
        created = client.post(root + "/reviews", json=data, headers=HEADERS)
        assert created.status_code == 201
        path = root + "/reviews/" + str(created.json()["id"])
        assert client.get(path + "/export/json", headers=HEADERS).status_code == 409
        resolved = client.post(
            path + "/resolve",
            json={"revision": 0, "fingerprint": fingerprint, "action": "approve"},
            headers=HEADERS,
        )
        assert resolved.status_code == 200
        assert (
            client.get(path + "/export/json", headers=HEADERS).json()["facts"]
            == (data["extraction"]["facts"])
        )
        assert client.get("/api/v1/time/reviews", headers=HEADERS).status_code == 404
    assert {p.name for p in tmp_path.glob("*.sqlite3")} == {"work_reports.sqlite3"}


def test_supervisor_success_and_hung_child(tmp_path: Path) -> None:
    command = [
        sys.executable,
        "-c",
        "import os,pathlib; p=pathlib.Path(os.environ['MEP_EVALUATION_REPORT']);"
        " (p/'summary.json').write_text('{\\\"evaluation_status\\\":\\\"complete\\\"}')",
    ]
    completed = tmp_path / "completed"
    assert supervise(command, completed, seconds=5, reserve=1) == "complete"
    assert (
        json.loads((completed / "supervisor.json").read_text())["status"] == "complete"
    )
    hung = tmp_path / "hung"
    command = [
        sys.executable,
        "-c",
        "import os,pathlib,time; p=pathlib.Path(os.environ['MEP_EVALUATION_REPORT']);"
        " (p/'cases.jsonl').write_text('partial\\n'); time.sleep(60)",
    ]
    started = time.monotonic()
    assert supervise(command, hung, seconds=3, reserve=1) == "incomplete"
    assert time.monotonic() - started < 5
    assert (hung / "cases.jsonl").read_text() == "partial\n"
    assert json.loads((hung / "supervisor.json").read_text())["reason"] == "deadline"


def test_remaining_budget() -> None:
    assert 0 < remaining_call_seconds(time.monotonic() + 1, 120) <= 1
    with pytest.raises(TimeoutError):
        remaining_call_seconds(time.monotonic() - 1, 120)
