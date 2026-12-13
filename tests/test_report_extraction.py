"""Supervised reports use one durable reservation per attempted extraction."""

import sqlite3
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.pilot_app import create_pilot_app
from app.providers import StructuredRequest
from app.report_store import ReportStore
from app.report_task import ReportExtraction, ReportFact
from app.settings import Settings
from tests.test_module_pilot import prepare
from tests.test_pilot_runtime import HEADERS, TOKEN
from tests.test_time_worker import message


class MockReportProvider:
    def __init__(self) -> None:
        self.calls = 0
        self.fail = False

    def generate(
        self, model: str, request: StructuredRequest
    ) -> tuple[BaseModel, dict]:
        self.calls += 1
        assert request.name == "work_report"
        assert "synthetic-a" not in str(request.data)
        if self.fail:
            raise RuntimeError("Synthetic provider failure")
        return (
            ReportExtraction(
                facts=[
                    ReportFact(
                        line=1,
                        kind="activity",
                        evidence=request.data["lines"][0]["text"],
                    )
                ]
            ),
            {},
        )


def test_persistent_report_call_budget(tmp_path: Path) -> None:
    prepare(tmp_path)
    settings = Settings(
        data=tmp_path,
        module="work_reports",
        output_format="json",
        ai_daily_call_limit=2,
    )
    provider = MockReportProvider()
    app = create_pilot_app(settings, token=TOKEN, actor="op", provider=provider)
    with TestClient(app) as client:
        root = "/api/v1/reports"
        fingerprint = client.get(root + "/catalog", headers=HEADERS).json()[
            "fingerprint"
        ]
        item = message().model_copy(update={"text": "synthetic-a revisó el informe"})
        data = {
            "source": "bridge",
            "message": item.model_dump(),
            "issue_id": "QS-1",
            "fingerprint": fingerprint,
        }
        assert client.post(root + "/extract", json=data).status_code == 401
        result = client.post(root + "/extract", json=data, headers=HEADERS)
        assert result.status_code == 201
        assert (
            client.post(root + "/extract", json=data, headers=HEADERS).json()
            == result.json()
        )
        assert provider.calls == 1
        path = root + "/reviews/" + str(result.json()["id"])
        assert client.get(path, headers=HEADERS).json()["state"] == "review"
        data["message"]["id"] = "m2"
        provider.fail = True
        assert (
            client.post(root + "/extract", json=data, headers=HEADERS).status_code
            == 502
        )
        assert provider.calls == 2
    reopened = create_pilot_app(settings, token=TOKEN, actor="op", provider=provider)
    with TestClient(reopened) as client:
        assert (
            client.post(root + "/extract", json=data, headers=HEADERS).status_code
            == 429
        )
    assert provider.calls == 2


def test_exact_v1_report_migration(tmp_path: Path) -> None:
    store = ReportStore(tmp_path / "report.sqlite3")
    with closing(sqlite3.connect(store.path)) as db:
        db.execute("DROP TABLE report_call_budget")
        db.execute("PRAGMA user_version=1")
        db.commit()
    reopened = ReportStore(store.path)
    with closing(sqlite3.connect(reopened.path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM report_call_budget").fetchone()[0] == 0
