"""Offline tests for operational readiness, recovery and authenticated APIs."""

import json
import re
import sqlite3
import threading
import time
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.domain import Line, Order
from app.excel import read_catalog, read_mapping
from app.main import create_app
from app.observability import Telemetry
from app.settings import Settings
from app.store import Store
from app.worker import process_one, run_worker
from scripts import check_health, save_env
from scripts.demo import create_examples


@pytest.fixture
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


def test_dotenv_precedence_and_secret_repr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "private.env"
    path.write_text(
        "ADMIN_PASSWORD='literal-dollar-$VALUE'\n"
        "DATA_DIR='test-data'\n"
        "OPENAI_MODEL=from-file\n",
        encoding="utf-8",
    )
    path.chmod(0o600)
    monkeypatch.setenv("MEP_ENV_FILE", str(path))
    monkeypatch.setenv("OPENAI_MODEL", "from-shell")
    settings = Settings.from_env()
    assert settings.model == "from-shell" and settings.data == Path("test-data")
    assert settings.admin_password == "literal-dollar-$VALUE"
    assert "literal-dollar" not in repr(settings)
    monkeypatch.setenv("MEP_ENV_FILE", str(tmp_path / "absent"))
    with pytest.raises(ValueError, match="MEP_ENV_FILE"):
        Settings.from_env()


def test_save_env_never_overwrites(
    config: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", config.admin_password)
    monkeypatch.setenv("CSRF_SECRET", config.csrf_secret)
    monkeypatch.setenv("DATA_DIR", str(config.data))
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv("UNRELATED_SECRET", "not-for-this-app")
    path = tmp_path / ".env"
    monkeypatch.setattr("sys.argv", ["save_env", "--output", str(path)])
    save_env.main()
    content = path.read_text(encoding="utf-8")
    assert config.admin_password in content
    assert "not-for-this-app" not in content
    assert config.admin_password not in capsys.readouterr().out
    with pytest.raises(FileExistsError):
        save_env.main()
    assert path.read_text(encoding="utf-8") == content


def test_readiness_and_privacy(
    config: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(config, start_worker=False)
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/ready").status_code == 503
        assert client.get("/status").status_code == 401
        assert client.get("/api/v1/status").status_code == 404
        app.state.telemetry.tick("idle")
        assert client.get("/ready").json() == {"status": "ready"}
        request = client.get("/webhook?hub.verify_token=synthetic-secret")
        assert request.status_code == 403 and request.headers["X-Request-ID"]
        assert "synthetic-secret" not in json.dumps(app.state.telemetry.snapshot())
        status = client.get("/status", auth=("admin", config.admin_password))
        assert status.status_code == 200 and "Base de datos" in status.text

        def unavailable(*args: object, **kwargs: object) -> None:
            raise RuntimeError("sensitive failure detail")

        monkeypatch.setattr(app.state.store, "list_rows", unavailable)
        monkeypatch.setattr(app.state.store, "operational_counts", unavailable)
        assert client.get("/health").status_code == 503
        assert client.get("/ready").status_code == 503
        assert (
            "sensitive failure detail"
            not in client.get("/status", auth=("admin", config.admin_password)).text
        )


def test_site_api_is_opt_in(config: Settings) -> None:
    settings = replace(config, site_api_token="s" * 40)
    app = create_app(settings, start_worker=False)
    headers = {"Authorization": "Bearer " + settings.site_api_token}
    with TestClient(app) as client:
        assert client.get("/api/v1/status").status_code == 401
        assert (
            client.get(
                "/api/v1/status", headers={"Authorization": "Bearer bad"}
            ).status_code
            == 401
        )
        response = client.get("/api/v1/status", headers=headers)
        assert response.status_code == 200
        assert "queue" in response.json()
        assert settings.site_api_token not in response.text
        assert client.get("/api/v1/orders", headers=headers).status_code == 403
        assert (
            client.post(
                "/api/v1/reviews/1/resolve", headers=headers, json={"action": "ignore"}
            ).status_code
            == 403
        )
        assert (
            "access-control-allow-origin"
            not in client.options(
                "/api/v1/status", headers={"Origin": "https://example.invalid"}
            ).headers
        )
    with pytest.raises(ValueError, match="SITE_API_TOKEN"):
        replace(config, site_api_allow_orders=True).validate()


def test_operator_api_roundtrip_and_conflicts(config: Settings) -> None:
    settings = replace(config, site_api_token="s" * 40, site_api_allow_orders=True)
    app = create_app(settings, start_worker=False)
    store = app.state.store
    store.ingest(
        [("message-1", "synthetic-customer", "2 kg de patata", int(time.time()))]
    )
    job = store.claim(0, 0, 30)
    order = Order(lines=[Line(sku="P002", quantity="2", unit="kg")], delivery_date=None)
    store.finish(job, order, [], "", False, False)
    headers = {"Authorization": "Bearer " + settings.site_api_token}
    with TestClient(app) as client:
        assert client.get("/api/v1/catalog", headers=headers).status_code == 200
        assert (
            client.get("/api/v1/reviews", headers=headers).json()[0]["id"] == job["id"]
        )
        path = f"/api/v1/reviews/{job['id']}"
        assert (
            client.get(path, headers=headers).json()["proposed"] == order.model_dump()
        )
        assert client.get("/api/v1/export", headers=headers).status_code == 409
        assert (
            client.post(
                path + "/resolve",
                headers=headers,
                json={"action": "apply", "order": {}},
            ).status_code
            == 400
        )
        assert (
            client.post(
                path + "/resolve",
                headers=headers,
                json={"action": "apply", "order": order.model_dump()},
            ).status_code
            == 200
        )
        assert (
            client.post(
                path + "/resolve", headers=headers, json={"action": "ignore"}
            ).status_code
            == 409
        )
        item = client.get("/api/v1/orders", headers=headers).json()["items"][0]
        assert item["order"] == order.model_dump()
        assert (
            client.get("/api/v1/export", headers=headers).json()[0]["lines"]
            == order.model_dump()["lines"]
        )
        assert (
            client.post(
                f"/api/v1/orders/{item['id']}/close", headers=headers
            ).status_code
            == 200
        )
        assert client.get("/", auth=("admin", config.admin_password)).status_code == 200


def test_provider_outage_records_retry_without_leaking(config: Settings) -> None:
    settings = replace(config, demo=False, api_key="mock", meta_phone_id="test")
    store = Store(settings.data / "orders.sqlite3")
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    store.ingest([("msg", "customer", "private-message", int(time.time()))])
    telemetry = Telemetry()

    def fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "private-provider-error"})

    with httpx.Client(transport=httpx.MockTransport(fail)) as client:
        assert process_one(store, settings, catalog, client, telemetry=telemetry)
    snapshot = telemetry.snapshot()
    assert snapshot["provider"] == "last_error"
    assert any(event.get("code") == "http_429" for event in snapshot["recent"])
    assert "private-" not in json.dumps(snapshot)
    assert store.operational_counts()["retry_waiting"] == 1


def test_worker_recovers_interrupted_attempt(
    config: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(config.data / "orders.sqlite3")
    catalog = read_catalog(config.data / "catalog.xlsx", read_mapping(config.config))
    store.ingest([("msg", "customer", "test", int(time.time()))])
    telemetry = Telemetry()
    stop = threading.Event()
    calls = []

    def fake_process(*args: object, **kwargs: object) -> bool:
        calls.append(1)
        if len(calls) == 1:
            assert store.claim(0, 0, 30)
            raise RuntimeError("storage interrupted")
        assert store.operational_counts()["jobs"] == {"queued": 1}
        stop.set()
        return False

    monkeypatch.setattr("app.worker.process_one", fake_process)
    monkeypatch.setattr(stop, "wait", lambda _: False)
    run_worker(store, config, catalog, stop, telemetry=telemetry)
    assert len(calls) == 2
    snapshot = telemetry.snapshot()
    assert snapshot["events"]["worker_recovered"] == 1
    assert snapshot["worker"] == "stopped" and not snapshot["worker_ready"]


def test_external_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        check_health.httpx,
        "get",
        lambda *args, **kwargs: httpx.Response(200, json={"status": "ready"}),
    )
    assert check_health.probe("https://example.invalid")
    monkeypatch.setattr(
        check_health.httpx, "get", lambda *args, **kwargs: httpx.Response(503)
    )
    assert not check_health.probe("https://example.invalid")
    with pytest.raises(ValueError):
        check_health.probe("http://example.invalid")


def test_review_shortcuts_and_next(config: Settings) -> None:
    app = create_app(config, start_worker=False)
    store = app.state.store
    order = Order(lines=[Line(sku="P002", quantity="2", unit="kg")], delivery_date=None)
    for mid, customer in (("one", "a"), ("two", "a"), ("three", "b")):
        store.ingest([(mid, customer, "2 kg de patata", int(time.time()))])
        job = store.claim(0, 0, 30)
        store.finish(job, order, [], "", False, False)
    auth = (config.admin_user, config.admin_password)
    with TestClient(app) as client:
        inbox = client.get("/reviews", auth=auth)
        assert inbox.status_code == 200 and 'class="review-card"' in inbox.text
        for jid in (1, 2, 3):
            assert f'href="/reviews/{jid}"' in inbox.text
        flow = client.get("/flow?job=1", auth=auth)
        assert flow.status_code == 200 and 'href="/reviews/2"' in flow.text
        first = client.get(
            "/reviews?next_review=true", auth=auth, follow_redirects=False
        )
        assert first.headers["location"] == "/reviews/1"
        page = client.get("/reviews/1", auth=auth)
        assert page.status_code == 200 and "Guardar y siguiente" in page.text
        assert "Mensajes originales" in page.text
        blocked = client.get("/reviews/2", auth=auth)
        assert "Guardar y siguiente" not in blocked.text
        assert "Resuelve primero" in blocked.text
        csrf = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
        saved = client.post(
            "/reviews/1",
            auth=auth,
            data={
                "csrf": csrf,
                "revision": "0",
                "continue": "1",
                "action": "apply",
                "sku": "P002",
                "qty": "2",
            },
            follow_redirects=False,
        )
        assert saved.status_code == 303
        assert saved.headers["location"] == "/reviews?next_review=true"
        next_page = client.get(
            saved.headers["location"], auth=auth, follow_redirects=False
        )
        assert next_page.headers["location"] == "/reviews/2"
        assert store.list_rows("SELECT state FROM jobs ORDER BY id") == [
            {"state": "applied"},
            {"state": "review"},
            {"state": "review"},
        ]


def test_review_snapshot_is_consistent_during_concurrent_reprocessing(
    config: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(config.data / "orders.sqlite3")
    store.ingest([("synthetic", "customer", "2 kg patata", 100)])
    job = store.claim(0, 0, 30)
    assert job is not None
    jid = job["id"]
    order = Order(lines=[Line(sku="P002", quantity="2", unit="kg")], delivery_date=None)
    store.finish(job, order, ["synthetic issue"], "", False, False)
    original_context = store._context

    def change_after_read(
        db: sqlite3.Connection, captured: dict
    ) -> tuple[Order | None, list[dict]]:
        result = original_context(db, captured)
        # A separate WAL writer changes the review after the read snapshot began.
        with store.tx(True) as writer:
            writer.execute(
                "UPDATE jobs SET state='queued',review_revision=1,"
                "proposed=NULL,issues=NULL WHERE id=?",
                (jid,),
            )
        return result

    monkeypatch.setattr(store, "_context", change_after_read)
    detail = store.review_detail(jid)
    assert detail is not None
    assert detail["job"]["review_revision"] == 0
    assert detail["proposed"] == order.model_dump()
    assert detail["issues"] == ["synthetic issue"]
    assert detail["gate"]["state"] == "ready"
    assert detail["messages"][0]["text"] == "2 kg patata"
    assert store.review_detail(jid) is None
    assert store.review_rows() == []
