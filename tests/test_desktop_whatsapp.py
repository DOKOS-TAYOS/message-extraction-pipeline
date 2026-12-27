"""User-owned Meta setup, actual TCP listener isolation and signed local events."""

import base64
import hashlib
import hmac
import json
import os
import socket
import time
from pathlib import Path

import httpx
import pytest

from app.desktop_service import DesktopService
from app.desktop_state import INGRESS_KEY, DesktopState, DesktopStore
from app.main import create_app
from app.settings import Settings
from app.windows_dpapi import WindowsDPAPI
from scripts.demo import create_examples

MAPPING = Path(__file__).resolve().parents[1] / "config" / "mapping.json"
PHONE = "123456789012345"
OTHER_PHONE = "987654321098765"
SECRET = "synthetic-meta-app-secret-0000000000"


class TestCipher:
    """Non-secure test double; the Windows-specific test uses real DPAPI."""

    __test__ = False

    def protect(self, data: bytes) -> bytes:
        return base64.b64encode(data)

    def unprotect(self, data: bytes) -> bytes:
        return base64.b64decode(data, validate=True)


def cloud(state: DesktopState, credential: str = "synthetic-model-key") -> DesktopState:
    return state.configure(
        mode="connected",
        slot="cloud",
        provider="openai",
        model="orders",
        endpoint="https://api.openai.com/v1",
        fallback="",
        timeout=35,
        credential=credential,
        clear_credential=False,
        allow_remote=True,
    )


def connected(state: DesktopState) -> DesktopState:
    return state.configure(
        mode="connected",
        slot="local",
        provider="llama_cpp",
        model="orders",
        endpoint="http://127.0.0.1:8080/v1",
        fallback="",
        timeout=35,
        credential="",
        clear_credential=False,
        allow_remote=False,
    )


def configured() -> DesktopState:
    return connected(DesktopState.initial()).configure_whatsapp(
        PHONE, SECRET, allow_public=True
    )


def test_whatsapp_persistence_and_independent_credentials(tmp_path: Path) -> None:
    initial = DesktopState.initial()
    # Previously saved version-1 snapshots remain readable.
    legacy = initial.model_dump()
    del legacy["whatsapp"]
    assert DesktopState.model_validate(legacy).whatsapp is None
    state = configured()
    store = DesktopStore(tmp_path / "settings.bin", TestCipher())
    store.save(state)
    assert store.load() == state
    assert SECRET not in repr(state)
    assert SECRET.encode() not in store.path.read_bytes()
    assert state.whatsapp is not None
    token = state.whatsapp.verify_token
    assert token not in repr(state)
    assert len(token) >= 32 and token != SECRET
    assert cloud(state).whatsapp == state.whatsapp
    # Saved configuration persists but has no effect in demo mode.
    demo = state.configure(
        mode="demo",
        slot="local",
        provider="llama_cpp",
        model="orders",
        endpoint="http://127.0.0.1:8080/v1",
        fallback="",
        timeout=35,
        credential="",
        clear_credential=False,
        allow_remote=False,
    )
    assert demo.whatsapp == state.whatsapp
    assert demo.settings(tmp_path, MAPPING).meta_secret == ""
    assert demo.settings(tmp_path, MAPPING).whatsapp_sources == "{}"
    assert connected(demo).settings(tmp_path, MAPPING).meta_secret == SECRET
    disabled = state.disable_whatsapp()
    assert disabled.whatsapp is not None and not disabled.whatsapp.enabled
    assert disabled.settings(tmp_path, MAPPING).whatsapp_sources == "{}"
    assert disabled.configure_whatsapp(PHONE, "", allow_public=True) == state
    assert disabled.disable_whatsapp(forget=True).whatsapp is None
    changed = state.configure_whatsapp(OTHER_PHONE, SECRET, allow_public=True)
    assert changed.whatsapp is not None and changed.whatsapp.verify_token != token
    assert json.loads(changed.settings(tmp_path, MAPPING).whatsapp_sources) == {
        f"desktop-wa-{OTHER_PHONE}": OTHER_PHONE
    }


@pytest.mark.parametrize(
    "phone,secret,confirm",
    [
        (PHONE, SECRET, False),
        ("not-a-phone-id", SECRET, True),
        (OTHER_PHONE, "", True),
        (PHONE, "too-short", True),
        (PHONE, "bad whitespace " * 4, True),
    ],
)
def test_whatsapp_invalid_settings_rejected(
    phone: str, secret: str, confirm: bool
) -> None:
    with pytest.raises(ValueError):
        configured().configure_whatsapp(phone, secret, allow_public=confirm)


def test_whatsapp_cannot_reuse_other_secrets() -> None:
    state = configured()
    with pytest.raises(ValueError, match="independent"):
        state.configure_whatsapp(PHONE, state.ingress_secret, allow_public=True)
    with pytest.raises(ValueError, match="independent"):
        cloud(state, credential=SECRET)


def wait_ready(service: DesktopService) -> None:
    until = time.monotonic() + 10
    while not service.ready and service.running and time.monotonic() < until:
        time.sleep(0.05)
    assert service.ready


def stop(service: DesktopService) -> None:
    service.stop()
    assert service.thread is not None
    service.thread.join(timeout=20)
    assert not service.running


def event(phone: str = PHONE) -> bytes:
    return json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "metadata": {"phone_number_id": phone},
                                "messages": [
                                    {
                                        "id": "test.id",
                                        "from": "555000000",
                                        "timestamp": str(int(time.time())),
                                        "type": "text",
                                        "text": {"body": "Pedido ficticio"},
                                    },
                                    {
                                        "id": "test.audio",
                                        "from": "555000000",
                                        "timestamp": str(int(time.time())),
                                        "type": "audio",
                                        "audio": {"id": "1000"},
                                    },
                                ],
                            },
                        }
                    ]
                }
            ],
        }
    ).encode()


def sign(body: bytes) -> dict[str, str]:
    return {
        "X-Hub-Signature-256": "sha256="
        + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    }


def test_dual_listener_real_socket_denies_panel_and_ingests_only_signed_text(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = configured()
    assert state.whatsapp is not None
    settings = state.settings(tmp_path, MAPPING)
    create_examples(settings.data)
    app = None

    def make_app(config: Settings) -> object:
        nonlocal app
        app = create_app(config, start_worker=False)
        return app

    monkeypatch.setattr("app.desktop_service.create_app", make_app)
    service = DesktopService(tmp_path, MAPPING, port=0, webhook_port=0)
    service.start(state)
    try:
        wait_ready(service)
        panel, webhook = service.address, service.webhook_address
        assert panel != webhook and webhook.startswith("http://127.0.0.1:")
        params = {
            "hub.mode": "subscribe",
            "hub.verify_token": state.whatsapp.verify_token,
            "hub.challenge": "fictional-challenge",
        }
        with httpx.Client(trust_env=False, timeout=5) as client:
            assert client.get(panel + "/health").status_code == 200
            assert client.get(panel + "/webhook", params=params).status_code == 404
            for path in (
                "/",
                "/health",
                "/ready",
                "/settings/ai",
                "/docs",
                "/openapi.json",
                "/assets/test",
                "/ingest/desktop",
                "/webhook/",
                "/web%68ook",
            ):
                assert (
                    client.get(
                        webhook + path,
                        auth=("admin", state.operator_password),
                        headers={
                            "Host": panel.removeprefix("http://"),
                            "X-Forwarded-Port": panel.rsplit(":", 1)[1],
                        },
                        params=params,
                    ).status_code
                    == 404
                )
            for method in ("HEAD", "OPTIONS", "PUT", "DELETE"):
                assert (
                    client.request(
                        method, webhook + "/webhook", params=params
                    ).status_code
                    == 404
                )
            assert (
                client.post(webhook + "/ingest/desktop", content=b"{}").status_code
                == 404
            )
            assert (
                client.get(
                    webhook + "/webhook", params=params | {"hub.verify_token": "wrong"}
                ).status_code
                == 403
            )
            response = client.get(webhook + "/webhook", params=params)
            assert (
                response.status_code == 200 and response.text == "fictional-challenge"
            )
            body = event()
            assert client.post(webhook + "/webhook", content=body).status_code == 403
            assert (
                client.post(
                    webhook + "/webhook", content=b"{}", headers=sign(body)
                ).status_code
                == 403
            )
            for data in (event(OTHER_PHONE), body, body):
                assert (
                    client.post(
                        webhook + "/webhook", content=data, headers=sign(data)
                    ).status_code
                    == 200
                )
            big = b"x" * 1_000_001
            assert (
                client.post(
                    webhook + "/webhook", content=big, headers=sign(big)
                ).status_code
                == 413
            )
        assert app is not None
        rows = app.state.store.list_rows("SELECT id, customer FROM messages")
        assert len(rows) == 1
        assert f"desktop-wa-{PHONE}" in rows[0]["id"]
        assert f"desktop-wa-{PHONE}" in rows[0]["customer"]
        disabled = state.disable_whatsapp()
        assert service.webhook_address == webhook  # A saved change needs restart.
    finally:
        stop(service)
    assert service.webhook_address == ""
    service.start(disabled)
    try:
        wait_ready(service)
        assert not service.webhook_address
    finally:
        stop(service)


def test_webhook_bind_failure_releases_panel_and_preserves_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = configured()
    create_examples(state.settings(tmp_path, MAPPING).data)
    monkeypatch.setenv(INGRESS_KEY, "previous")
    with socket.socket() as blocked:
        blocked.bind(("127.0.0.1", 0))
        blocked.listen()
        with socket.socket() as panel:
            panel.bind(("127.0.0.1", 0))
            panel_port = panel.getsockname()[1]
        service = DesktopService(
            tmp_path, MAPPING, port=panel_port, webhook_port=blocked.getsockname()[1]
        )
        with pytest.raises(OSError):
            service.start(state)
        assert not service.running and not service.webhook_address
        assert os.environ[INGRESS_KEY] == "previous"

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", panel_port))


@pytest.mark.skipif(os.name != "nt", reason="Windows current-user DPAPI")
def test_whatsapp_real_dpapi_roundtrip(tmp_path: Path) -> None:
    state = configured()
    store = DesktopStore(tmp_path / "settings.bin", WindowsDPAPI())
    store.save(state)
    assert store.load() == state
    assert state.whatsapp is not None
    raw = store.path.read_bytes()
    assert state.whatsapp.app_secret.encode() not in raw
    assert state.whatsapp.verify_token.encode() not in raw
