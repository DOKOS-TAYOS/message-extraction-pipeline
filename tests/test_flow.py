"""Offline regression tests for the trace contract and operator UI."""

import json
import time
from dataclasses import replace
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.excel import read_catalog, read_mapping
from app.flow import detail, overview
from app.main import create_app
from app.settings import Settings
from app.store import Store
from app.worker import process_one
from scripts.demo import create_examples


def config(tmp_path: Path) -> Settings:
    create_examples(tmp_path)
    return Settings(
        data=tmp_path,
        admin_password="test-password-not-for-production",
        csrf_secret="c" * 32,
        debounce=0,
        max_wait=0,
        output_format="json",
    )


def test_real_masking_and_flow(tmp_path: Path) -> None:
    settings = replace(config(tmp_path), demo=False, api_key="mock")
    store = Store(tmp_path / "orders.sqlite3")
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    text = "Ponme 2 kg de patata. Correo: synthetic@example.com"
    store.ingest([("m", "customer", text, int(time.time()))])
    assert overview(store)["pending"] == 1

    def generate(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert "synthetic@example.com" not in payload["input"]
        assert "[PII_EMAIL_" in payload["input"]
        live = detail(store, 1)
        assert live["state"] == "processing"
        assert live["events"][-1]["phase"] == "model_started"
        result = {
            "intent": "new",
            "operations": [
                {
                    "action": "add",
                    "product": "patata",
                    "quantity": "2",
                    "unit": "kg",
                    "evidence": "2 kg de patata",
                }
            ],
            "delivery_date": None,
            "ambiguities": [],
            "evidence": "Ponme 2 kg de patata",
        }
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": json.dumps(result)}
                        ],
                    }
                ],
                "usage": {"input_tokens": 100, "output_tokens": 20},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(generate)) as client:
        assert process_one(store, settings, catalog, client)
    trace = detail(store, 1)
    assert trace["state"] == "review"
    events = trace["events"]
    assert [event["phase"] for event in events] == [
        "claimed",
        "batch_prepared",
        "masked",
        "model_started",
        "model_returned",
        "schema_checked",
        "locally_processed",
        "extracted",
        "validation_started",
        "validation_finished",
        "stored",
    ]
    assert events[2]["data"]["kinds"] == {"EMAIL": 1, "SENDER": 1}
    assert trace["usage"][0]["input_tokens"] == 100
    assert trace["proposed"]["lines"][0]["quantity"] == "2"
    assert "synthetic@example.com" not in json.dumps(trace)
    assert "[PII_EMAIL_" not in json.dumps(trace)


def test_flow_views_and_api_permissions(tmp_path: Path) -> None:
    settings = replace(config(tmp_path), site_api_token="s" * 40)
    app = create_app(settings, start_worker=False)
    store = app.state.store
    store.ingest([("m", "customer", "private text", int(time.time()))])
    job = store.claim(0, 0, 30)
    auth = ("admin", settings.admin_password)
    headers = {"Authorization": "Bearer " + settings.site_api_token}
    with TestClient(app) as client:
        assert client.get("/flow").status_code == 401
        response = client.get(f"/flow?job={job['id']}", auth=auth)
        assert response.status_code == 200
        assert "No hay trazas detalladas" in response.text
        assert "private text" not in response.text
        assert "script-src 'self'" in response.headers["content-security-policy"]
        assert "connect-src 'self'" in response.headers["content-security-policy"]
        assert client.get("/assets/panel.css").status_code == 200
        assert client.get("/assets/panel.js").status_code == 200
        assert client.get("/api/v1/flow", headers=headers).status_code == 403
    enabled = replace(settings, site_api_allow_orders=True)
    with TestClient(create_app(enabled, start_worker=False)) as client:
        assert client.get("/api/v1/flow").status_code == 401
        assert client.get("/api/v1/flow", headers=headers).status_code == 200
        response = client.get("/api/v1/flow/1", headers=headers)
        assert response.status_code == 200
        assert "private text" not in response.text
        assert response.json()["events"] == []
        assert client.get("/api/v1/flow/999", headers=headers).status_code == 404
