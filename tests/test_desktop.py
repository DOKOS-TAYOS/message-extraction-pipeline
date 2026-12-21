"""Desktop state and loopback lifecycle; no real providers or external services."""

import base64
import hashlib
import hmac
import json
import os
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.desktop_service import DesktopService
from app.desktop_state import INGRESS_KEY, DesktopState, DesktopStore
from app.main import create_app
from app.windows_dpapi import WindowsDPAPI
from scripts.demo import create_examples

ROOT = Path(__file__).resolve().parents[1]
MAPPING = ROOT / "config" / "mapping.json"


class TestCipher:
    """Test double only; production never uses this non-secure encoding."""

    __test__ = False

    def protect(self, data: bytes) -> bytes:
        return base64.b64encode(data)

    def unprotect(self, data: bytes) -> bytes:
        return base64.b64decode(data, validate=True)


def cloud(state: DesktopState, **overrides: object) -> DesktopState:
    values = {
        "mode": "connected",
        "slot": "cloud",
        "provider": "openai",
        "model": "synthetic-model",
        "endpoint": "https://api.openai.com/v1",
        "fallback": "",
        "timeout": 35,
        "credential": "synthetic-provider-key",
        "clear_credential": False,
        "allow_remote": True,
    }
    return state.configure(**(values | overrides))


def test_initial_desktop_is_offline_and_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "unused-legacy-test")
    monkeypatch.setenv("DEMO_MODE", "0")
    state = DesktopState.initial()
    settings = state.settings(tmp_path, MAPPING)
    assert settings.demo
    assert settings.data == tmp_path / "demo"
    assert settings.desktop_managed
    assert settings.ai_provider == "llama_cpp"
    assert settings.api_key == settings.ai_api_key == ""
    assert settings.json_sources == "{}"
    assert not settings.auto_accept
    assert len({state.operator_password, state.csrf_secret, state.ingress_secret}) == 3


def test_desktop_profiles_persist_without_cross_provider_key_reuse(
    tmp_path: Path,
) -> None:
    initial = DesktopState.initial()
    store = DesktopStore(tmp_path / "state.bin", TestCipher())
    state = cloud(initial)
    store.save(state)
    restarted = store.load()
    settings = restarted.settings(tmp_path, MAPPING)
    assert settings.data == tmp_path / "connected"
    assert not settings.demo
    assert settings.api_key == "synthetic-provider-key"
    assert settings.ai_api_key == ""
    assert restarted.operator_password == initial.operator_password
    assert "synthetic-provider-key" not in repr(restarted)
    assert b"synthetic-provider-key" not in store.path.read_bytes()
    retained = cloud(restarted, credential="", model="another-model")
    assert retained.settings(tmp_path, MAPPING).api_key == "synthetic-provider-key"
    local = retained.configure(
        mode="demo",
        slot="local",
        provider="llama_cpp",
        model="local-orders",
        endpoint="http://127.0.0.1:8080/v1",
        fallback="",
        timeout=90,
        credential="",
        clear_credential=False,
        allow_remote=False,
    )
    store.save(local)
    assert store.load().settings(tmp_path, MAPPING).api_key == ""
    assert store.load().settings(tmp_path, MAPPING).ai_timeout_seconds == 90
    assert (
        cloud(store.load(), credential="").settings(tmp_path, MAPPING).api_key
        == "synthetic-provider-key"
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"allow_remote": False},
        {"provider": "anthropic", "endpoint": "", "credential": ""},
        {"endpoint": "https://eu.api.openai.com/v1", "credential": ""},
        {
            "provider": "chat_completions",
            "endpoint": "https://example.invalid/v1",
            "credential": "",
        },
        {"credential": "", "clear_credential": True},
    ],
)
def test_cloud_requires_consent_and_destination_specific_key(overrides: dict) -> None:
    state = cloud(DesktopState.initial())
    with pytest.raises(ValueError):
        cloud(state, **overrides)


def test_atomic_store_refuses_corrupt_data_and_keeps_previous_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = DesktopStore(tmp_path / "state.bin", TestCipher())
    state = store.load_or_create()
    original = store.path.read_bytes()

    def fail(_source: Path, _destination: Path) -> None:
        raise OSError("synthetic write failure")

    with monkeypatch.context() as patch:
        patch.setattr("app.desktop_state.os.replace", fail)
        with pytest.raises(ValueError, match="Could not save"):
            store.save(cloud(state))
    assert store.path.read_bytes() == original
    store.path.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="Could not decrypt"):
        store.load_or_create()
    assert store.path.read_bytes() == b"corrupt"


def test_repeated_desktop_start_stop_uses_saved_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(INGRESS_KEY, "previous-environment-value")
    state = DesktopState.initial()
    service = DesktopService(tmp_path, MAPPING, port=0)
    service.start(state)
    try:
        until = time.monotonic() + 10
        while not service.ready and service.running and time.monotonic() < until:
            time.sleep(0.05)
        assert service.ready
        with httpx.Client(trust_env=False, timeout=5) as client:
            assert client.get(service.address + "/health").status_code == 200
            assert client.get(service.address + "/").status_code == 401
            response = client.get(
                service.address + "/settings/ai",
                auth=("admin", state.operator_password),
            )
            assert response.status_code == 200
            assert "ventana de configuración de escritorio" in response.text
            assert "Modo demo" in response.text
            assert state.ingress_secret not in response.text
        _pending = cloud(state)
        assert service.active_profile == "local"
        assert service.active_mode == "demo"
    finally:
        service.stop()
        assert service.thread is not None
        service.thread.join(timeout=20)
    assert not service.running
    assert os.environ[INGRESS_KEY] == "previous-environment-value"
    assert not (tmp_path / "connected" / "orders.sqlite3").exists()
    assert (tmp_path / "demo" / "orders.sqlite3").exists()
    changed = state.configure(
        mode="demo",
        slot="local",
        provider="llama_cpp",
        model="changed-local-model",
        endpoint="http://127.0.0.1:8080/v1",
        fallback="",
        timeout=35,
        credential="",
        clear_credential=False,
        allow_remote=False,
    )
    service.start(changed)
    try:
        until = time.monotonic() + 10
        while not service.ready and service.running and time.monotonic() < until:
            time.sleep(0.05)
        assert service.ready
        with httpx.Client(trust_env=False, timeout=5) as client:
            response = client.get(
                service.address + "/settings/ai",
                auth=("admin", state.operator_password),
            )
            assert "changed-local-model" in response.text
    finally:
        service.stop()
        assert service.thread is not None
        service.thread.join(timeout=20)
    assert not service.running
    assert os.environ[INGRESS_KEY] == "previous-environment-value"
    # The connected path refuses to fill real data with demo workbooks.
    with pytest.raises(ValueError, match="catalog.xlsx"):
        service.start(_pending)
    assert not (tmp_path / "connected" / "catalog.xlsx").exists()


def test_connected_desktop_uses_existing_signed_ingestion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = DesktopState.initial().configure(
        mode="connected",
        slot="local",
        provider="llama_cpp",
        model="local-orders",
        endpoint="http://127.0.0.1:8080/v1",
        fallback="",
        timeout=35,
        credential="",
        clear_credential=False,
        allow_remote=False,
    )
    settings = state.settings(tmp_path, MAPPING)
    create_examples(
        settings.data
    )  # Synthetic fixture, not launcher production behavior.
    monkeypatch.setenv(INGRESS_KEY, state.ingress_secret)
    body = json.dumps(
        {
            "messages": [
                {
                    "id": "test-message",
                    "sender": "test-customer",
                    "text": "Ponme 2 kg de patatas",
                    "timestamp": int(time.time()),
                }
            ]
        }
    ).encode()
    signature = (
        "sha256="
        + hmac.new(state.ingress_secret.encode(), body, hashlib.sha256).hexdigest()
    )
    with TestClient(create_app(settings, start_worker=False)) as client:
        assert client.post("/ingest/desktop", content=body).status_code == 403
        response = client.post(
            "/ingest/desktop",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Source-Signature": signature,
            },
        )
        assert response.status_code == 200
        assert (
            client.post("/demo", auth=("admin", state.operator_password)).status_code
            != 200
        )
    assert (tmp_path / "connected" / "orders.sqlite3").is_file()
    assert not (tmp_path / "demo").exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows current-user DPAPI")
def test_real_windows_dpapi(tmp_path: Path) -> None:
    cipher = WindowsDPAPI()
    store = DesktopStore(tmp_path / "state.bin", cipher)
    state = cloud(DesktopState.initial())
    store.save(state)
    raw = store.path.read_bytes()
    assert b"synthetic-provider-key" not in raw
    assert state.operator_password.encode() not in raw
    assert store.load() == state
    corrupted = bytearray(raw)
    corrupted[len(corrupted) // 2] ^= 0xFF
    store.path.write_bytes(corrupted)
    with pytest.raises(ValueError):
        store.load()


@pytest.mark.skipif(os.name == "nt", reason="DPAPI is available on Windows")
def test_no_plaintext_fallback_outside_windows() -> None:
    with pytest.raises(ValueError, match="DPAPI"):
        WindowsDPAPI()
