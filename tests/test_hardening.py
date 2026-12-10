"""Regression coverage for bounded, backwards-compatible security controls."""

import asyncio
import os
import time
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from fastapi.responses import Response
from fastapi.testclient import TestClient

from app.excel import read_catalog, read_mapping
from app.main import create_app
from app.security import WindowLimit
from app.settings import Settings
from app.store import Store
from app.worker import process_one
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
        site_api_token="s" * 40,
        site_api_allow_orders=True,
    )


def test_window_is_bounded_and_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [100.0]
    monkeypatch.setattr("app.security.time.monotonic", lambda: now[0])
    limit = WindowLimit(2, capacity=2)
    limit.record("a")
    limit.record("a")
    assert limit.remaining_wait("a") > 0
    now[0] += 60
    assert limit.remaining_wait("a") == 0
    limit.record("b")
    limit.record("c")
    assert len(limit.entries) == 2


def test_operator_throttle_keeps_health_available(config: Settings) -> None:
    settings = replace(config, auth_failures_per_minute=2)
    app = create_app(settings, start_worker=False)
    with TestClient(app) as client:
        for _ in range(2):
            assert client.get("/").status_code == 401
        auth = (settings.admin_user, settings.admin_password)
        assert client.get("/", auth=auth).status_code == 200
        for _ in range(2):
            assert client.get("/", auth=("admin", "bad")).status_code == 401
        limited = client.get("/", auth=auth)
        assert limited.status_code == 429
        assert int(limited.headers["Retry-After"]) > 0
        assert limited.headers["Cache-Control"] == "no-store"
        assert client.get("/health").status_code == 200
        headers = {"Authorization": "Bearer " + settings.site_api_token}
        assert client.get("/api/v1/status", headers=headers).status_code == 200
        assert client.get("/webhook").status_code == 403
        assert app.state.telemetry.snapshot()["events"]["authentication_failed"] == 2


def test_request_limit_and_security_headers(config: Settings) -> None:
    app = create_app(
        replace(config, operator_requests_per_minute=1), start_worker=False
    )
    with TestClient(app, base_url="https://testserver") as client:
        headers = {"Authorization": "Bearer " + config.site_api_token}
        response = client.get("/api/v1/status", headers=headers)
        assert response.status_code == 200
        assert response.headers["Strict-Transport-Security"]
        assert "camera=()" in response.headers["Permissions-Policy"]
        assert client.get("/api/v1/status", headers=headers).status_code == 429
        assert client.get("/health").status_code == 200


def test_budget_persists_and_preserves_messages(config: Settings) -> None:
    settings = replace(config, demo=False, ai_daily_call_limit=1)
    path = config.data / "orders.sqlite3"
    store = Store(path)
    assert store.reserve_inference(1, 0, 0, 0)
    store = Store(path)
    assert not store.reserve_inference(1, 0, 0, 0)
    store.ingest([("m", "customer", "2 kg de patatas", int(time.time()))])
    catalog = read_catalog(config.data / "catalog.xlsx", read_mapping(config.config))

    def fail(request: httpx.Request) -> httpx.Response:
        pytest.fail("Budget guard must not call the provider")

    with httpx.Client(transport=httpx.MockTransport(fail)) as client:
        assert process_one(store, settings, catalog, client)
    assert store.list_rows("SELECT state FROM jobs") == [{"state": "queued"}]
    assert store.operational_counts()["inference_pause"]["category"] == "budget"
    assert store.list_rows("SELECT text FROM messages") == [{"text": "2 kg de patatas"}]


def test_token_and_monthly_call_limits(config: Settings) -> None:
    store = Store(config.data / "orders.sqlite3")
    assert store.reserve_inference(0, 1, 0, 0)
    assert not store.reserve_inference(0, 1, 0, 0)
    store.usage(1, "synthetic", {"input_tokens": 10, "output_tokens": 5})
    assert not store.reserve_inference(0, 0, 15, 0)
    assert not store.reserve_inference(0, 0, 0, 15)
    assert store.reserve_inference(0, 0, 16, 16)


def test_private_database_and_retention(config: Settings) -> None:
    path = config.data / "orders.sqlite3"
    store = Store(path)
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
    now = int(time.time())
    store.ingest([("m", "customer", "old text", now)])
    job = store.claim(0, 0, 30)
    store.finish(job, None, [], "", True, True)
    with store.tx(True) as db:
        db.execute("UPDATE jobs SET finished=?", (now - 3 * 86400,))
    store.ingest([("pending", "customer", "pending text", now)])
    assert store.purge_processed_text(2) == 1
    assert store.list_rows("SELECT text FROM messages ORDER BY id") == [
        {"text": ""},
        {"text": "pending text"},
    ]


def test_security_settings_are_validated(config: Settings) -> None:
    with pytest.raises(ValueError, match="nonnegative"):
        replace(config, ai_daily_call_limit=-1).validate()
    with pytest.raises(ValueError, match="independent"):
        replace(config, admin_password=config.csrf_secret).validate()


def test_reused_bridge_secret_is_rejected(
    config: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BRIDGE_SECRET", config.csrf_secret)
    settings = replace(config, json_sources='{"email":"BRIDGE_SECRET"}')
    with pytest.raises(ValueError, match="independent"):
        settings.validate()


def test_invalid_demo_flag_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_MODE", "true")
    with pytest.raises(ValueError, match="DEMO_MODE"):
        Settings.from_env()


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode check")
def test_permissive_env_warns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "permissive.env"
    path.write_text("", encoding="utf-8")
    path.chmod(0o644)
    monkeypatch.setenv("MEP_ENV_FILE", str(path))
    with pytest.warns(RuntimeWarning, match="group/other permissions"):
        Settings.from_env()


@pytest.mark.parametrize("count", [-1, True, 1.5, "12", 2**31])
def test_invalid_usage_counters_cannot_change_budget(
    config: Settings, count: object
) -> None:
    store = Store(config.data / "orders.sqlite3")
    with pytest.raises(ValueError, match="usage"):
        store.usage(1, "synthetic", {"input_tokens": count, "output_tokens": 0})
    assert not store.list_rows("SELECT * FROM usage")


def test_short_explicit_sender_codes_are_masked() -> None:
    from app.privacy import Masking

    masking = Masking()
    text = "Cliente C42, referencia C4200"
    masked = masking.mask(text, ("C42",))
    assert "Cliente C42," not in masked
    assert "C4200" in masked
    assert masking.restore(masked) == text


@pytest.mark.parametrize("user", ["bad:name", "bad\nname", "José"])
def test_invalid_basic_auth_username(config: Settings, user: str) -> None:
    with pytest.raises(ValueError, match="ADMIN_USER"):
        replace(config, admin_user=user).validate()


def test_concurrent_auth_guesses_reserve_failure_slots(config: Settings) -> None:
    async def run() -> None:
        app = create_app(
            replace(config, auth_failures_per_minute=2), start_worker=False
        )
        entered = 0
        both_entered = asyncio.Event()
        release = asyncio.Event()

        @app.get("/synthetic-auth-delay")
        async def delayed_failure() -> Response:
            nonlocal entered
            entered += 1
            if entered == 2:
                both_entered.set()
            await release.wait()
            return Response(status_code=401)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Basic synthetic"},
        ) as client:
            pending = [
                asyncio.create_task(client.get("/synthetic-auth-delay"))
                for _ in range(2)
            ]
            try:
                await asyncio.wait_for(both_entered.wait(), timeout=5)
                blocked = await asyncio.wait_for(
                    client.get("/synthetic-auth-delay"), timeout=5
                )
                assert blocked.status_code == 429
                assert entered == 2
            finally:
                release.set()
                results = await asyncio.gather(*pending)
            assert all(response.status_code == 401 for response in results)
            assert (await client.get("/synthetic-auth-delay")).status_code == 429

    asyncio.run(run())
