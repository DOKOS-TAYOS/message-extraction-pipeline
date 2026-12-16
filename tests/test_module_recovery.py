"""Offline recovery, issue reconciliation and owned server supervision."""

import hashlib
import json
import socket
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.issue_drafts import prepare_issue_proposal
from app.pilot_app import create_pilot_app
from app.report_backup import backup_report_store, restore_report_store
from app.report_store import ReportStore
from app.settings import Settings
from app.time_store import TimeStore
from app.time_task import TimeExtraction, build_time_request
from scripts.bounded_evaluate import checked_file_hash, native_profile
from scripts.evaluation_supervisor import supervise
from tests.test_module_pilot import prepare
from tests.test_pilot_runtime import HEADERS, SECRET, TOKEN
from tests.test_time_worker import FakeProvider
from tests.test_work_reports import DAY, example


def test_report_backup_recovery(tmp_path: Path) -> None:
    catalog, context, result = example()
    store = ReportStore(tmp_path / "report.sqlite3")
    draft = store.stage("m1", context, result, catalog)
    store.resolve(draft, 0, catalog, actor="op", approve=True)
    expected = store.render(draft, catalog)
    backup = backup_report_store(store, tmp_path / "backup.sqlite3")
    restored = ReportStore(restore_report_store(backup, tmp_path / "restored.sqlite3"))
    assert restored.render(draft, catalog) == expected
    assert restored.stage("m1", context, result, catalog) == draft
    with pytest.raises(FileExistsError):
        restore_report_store(backup, restored.path)
    foreign = TimeStore(tmp_path / "time.sqlite3")
    with pytest.raises(ValueError, match="Incompatible"):
        restore_report_store(foreign.path, tmp_path / "foreign.sqlite3")
    with closing(sqlite3.connect(backup)) as db:
        db.execute("CREATE TABLE unexpected(id INTEGER PRIMARY KEY)")
        db.commit()
    with pytest.raises(ValueError, match="schema"):
        restore_report_store(backup, tmp_path / "bad.sqlite3")


def test_issue_draft_operator_flow(tmp_path: Path) -> None:
    prepare(tmp_path)
    app = create_pilot_app(
        Settings(
            data=tmp_path,
            module="time_tracking",
            output_format="csv",
            ai_daily_call_limit=5,
            worker_interval=0.1,
        ),
        token=TOKEN,
        actor="op",
        provider=FakeProvider(),
        secrets={"bridge": SECRET},
    )
    pilot = app.state.pilot
    text = "Crea una tarea: Revisar informe"
    with pilot.catalogs.current() as snapshot:
        context, _ = build_time_request(
            snapshot.catalog, "bridge", "synthetic-a", text, DAY
        )
        batch = pilot.store.stage(
            "issue",
            context,
            TimeExtraction(intent="new_issue", activities=[]),
            snapshot.catalog,
        )
        fingerprint = snapshot.fingerprint
    proposal = prepare_issue_proposal(text, project_id="P1", epic_id="E1")
    path = f"/api/v1/time/issue-drafts/{batch}"
    payload = {
        "revision": 0,
        "fingerprint": fingerprint,
        "proposal": proposal.model_dump(),
    }
    with TestClient(app) as client:
        assert client.post(path, json=payload).status_code == 401
        result = client.post(path, json=payload, headers=HEADERS)
        assert result.status_code == 200
        assert result.json()["draft"]["provisional_id"] == f"draft:{batch}"
        assert client.get(path, headers=HEADERS).json() == result.json()
        decision = {
            "revision": 0,
            "fingerprint": fingerprint,
            "target_issue_id": "QS-1",
        }
        resolved = client.post(path + "/resolve", json=decision, headers=HEADERS)
        assert resolved.status_code == 200
        assert resolved.json()["draft"]["state"] == "reconciled"


def test_owned_native_server_cleanup(tmp_path: Path) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = [
        sys.executable,
        "-m",
        "http.server",
        str(port),
        "--bind",
        "127.0.0.1",
        "--directory",
        str(tmp_path),
    ]
    child = [
        sys.executable,
        "-c",
        "import os,pathlib,time; p=pathlib.Path(os.environ['MEP_EVALUATION_REPORT']);"
        " (p/'cases.jsonl').write_text('partial\\n'); time.sleep(60)",
    ]
    report = tmp_path / "report"
    started = time.monotonic()
    assert (
        supervise(
            child,
            report,
            seconds=5,
            reserve=1,
            server_command=server,
            server_port=port,
        )
        == "incomplete"
    )
    assert time.monotonic() - started < 7
    assert (report / "cases.jsonl").read_text() == "partial\n"
    assert json.loads((report / "supervisor.json").read_text())["reason"] == "deadline"
    with socket.socket() as sock:
        assert sock.connect_ex(("127.0.0.1", port)) != 0


def test_occupied_server_port_is_not_touched(tmp_path: Path) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        report = tmp_path / "blocked"
        assert (
            supervise(
                [sys.executable, "-c", "raise SystemExit(99)"],
                report,
                seconds=5,
                reserve=1,
                server_command=[sys.executable, "-c", "raise SystemExit(99)"],
                server_port=sock.getsockname()[1],
            )
            == "incomplete"
        )
        assert json.loads((report / "supervisor.json").read_text())["reason"] == (
            "port_in_use"
        )
        assert sock.fileno() >= 0


def test_native_profile_must_bind_loopback(tmp_path: Path) -> None:
    executable = tmp_path / "llama-server.exe"
    model_file = tmp_path / "model.gguf"
    executable.touch()
    model_file.touch()
    profile = [
        str(executable),
        "--model",
        str(model_file),
        "--alias",
        "mock",
        "--host",
        "127.0.0.1",
        "--port",
        "8080",
        "--no-webui",
    ]
    assert native_profile(profile, port=8080, model="mock") == profile
    with pytest.raises(ValueError, match="loopback"):
        native_profile(
            ["0.0.0.0" if arg == "127.0.0.1" else arg for arg in profile],
            port=8080,
            model="mock",
        )
    with pytest.raises(ValueError, match="duplicate"):
        native_profile(profile + ["--host", "0.0.0.0"], port=8080, model="mock")


def test_native_artifact_verification_is_bounded(tmp_path: Path) -> None:
    artifact = tmp_path / "synthetic.gguf"
    artifact.write_bytes(b"synthetic model fixture")
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    checked_file_hash(artifact, digest, time.monotonic() + 1)
    with pytest.raises(ValueError, match="hash mismatch"):
        checked_file_hash(artifact, "0" * 64, time.monotonic() + 1)
    with pytest.raises(TimeoutError):
        checked_file_hash(artifact, digest, time.monotonic() - 1)
