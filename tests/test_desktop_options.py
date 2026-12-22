"""Desktop options reuse core budget/speech validation and durable ingestion."""

import base64
import hashlib
import hmac
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.desktop_state import INGRESS_KEY, DesktopBudget, DesktopState, DesktopStore
from app.main import create_app
from scripts.demo import create_examples

MAPPING = Path(__file__).resolve().parents[1] / "config" / "mapping.json"
PHONE = "123456789012345"
APP_SECRET = "synthetic-desktop-meta-secret-00000"
MEDIA = "synthetic-media-access-for-test"
SPEECH_KEY = "synthetic-speech-key-for-test"


class TestCipher:
    __test__ = False

    def protect(self, data: bytes) -> bytes:
        return base64.b64encode(data)

    def unprotect(self, data: bytes) -> bytes:
        return base64.b64decode(data, validate=True)


def profile(
    state: DesktopState, *, cloud: bool = False, demo: bool = False
) -> DesktopState:
    return state.configure(
        mode="demo" if demo else "connected",
        slot="cloud" if cloud else "local",
        provider="openai" if cloud else "llama_cpp",
        model="synthetic-order-model",
        endpoint="https://api.openai.com/v1" if cloud else "http://127.0.0.1:8080/v1",
        fallback="",
        timeout=35,
        credential="synthetic-order-key" if cloud else "",
        clear_credential=False,
        allow_remote=cloud,
    )


def base() -> DesktopState:
    return profile(DesktopState.initial()).configure_whatsapp(
        PHONE, APP_SECRET, allow_public=True
    )


@pytest.fixture
def runtime(tmp_path: Path) -> tuple[str, str]:
    python = tmp_path / "synthetic-python.exe"
    python.touch()
    model = tmp_path / "model"
    model.mkdir()
    for name in ("config.json", "model.bin", "tokenizer.json"):
        (model / name).touch()
    return str(python), str(model)


def configure_audio(
    state: DesktopState, runtime: tuple[str, str], **overrides: object
) -> DesktopState:
    python, model = runtime
    values = {
        "engine": "whisper",
        "python": python,
        "model_dir": model,
        "language": "es",
        "preprocess": "raw",
        "graph_version": "v99.0",
        "media_token": MEDIA,
        "api_model": "",
        "azure_resource": "",
        "api_key": "",
        "allow_remote": False,
    }
    return state.configure_audio(**(values | overrides))


def remote(
    state: DesktopState, runtime: tuple[str, str], **overrides: object
) -> DesktopState:
    values = {
        "engine": "gemini",
        "api_model": "gemini-synthetic",
        "model_dir": "",
        "api_key": SPEECH_KEY,
        "allow_remote": True,
    }
    return configure_audio(state, runtime, **(values | overrides))


def test_budget_migration_persistence_and_shared_durable_usage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    initial = base()
    legacy = initial.model_dump()
    del legacy["audio"], legacy["budget"]
    assert DesktopState.model_validate(legacy).budget == DesktopBudget()
    budget = DesktopBudget(
        ai_daily_call_limit=1, ai_monthly_call_limit=2, ai_daily_token_limit=500
    )
    state = initial.configure_budget(budget)
    store = DesktopStore(tmp_path / "state.bin", TestCipher())
    store.save(state)
    assert store.load().budget == budget
    settings = state.settings(tmp_path, MAPPING)
    create_examples(settings.data)
    monkeypatch.setenv(INGRESS_KEY, state.ingress_secret)
    app = create_app(settings, start_worker=False)
    assert app.state.store.reserve_inference(1, 2, 500, 0)
    changed = profile(store.load(), cloud=True).settings(tmp_path, MAPPING)
    assert changed.data == settings.data
    assert changed.ai_daily_call_limit == 1
    assert changed.ai_monthly_call_limit == 2
    assert changed.ai_daily_token_limit == 500
    restarted = create_app(changed, start_worker=False)
    assert not restarted.state.store.reserve_inference(
        changed.ai_daily_call_limit,
        changed.ai_monthly_call_limit,
        changed.ai_daily_token_limit,
        changed.ai_monthly_token_limit,
    )


@pytest.mark.parametrize("value", [-1, True, 2**31, "1"])
def test_invalid_call_limits(value: object) -> None:
    with pytest.raises(ValueError):
        DesktopBudget(ai_daily_call_limit=value)


def test_local_audio_configuration_and_credential_lifecycle(
    tmp_path: Path,
    runtime: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = configure_audio(base(), runtime)
    store = DesktopStore(tmp_path / "state.bin", TestCipher())
    store.save(state)
    assert store.load() == state
    assert MEDIA not in repr(state)
    assert MEDIA.encode() not in store.path.read_bytes()
    settings = state.settings(tmp_path, MAPPING)
    monkeypatch.setenv(INGRESS_KEY, state.ingress_secret)
    settings.validate_audio()
    assert settings.audio_engine == "whisper"
    assert not settings.audio_allow_cloud
    assert settings.meta_media_token == MEDIA
    assert json.loads(settings.whatsapp_audio_sources) == [f"desktop-wa-{PHONE}"]
    assert profile(state, cloud=True).audio == state.audio
    demo = profile(state, demo=True).settings(tmp_path, MAPPING)
    assert demo.whatsapp_audio_sources == "[]" and not demo.meta_media_token
    disabled = state.disable_audio()
    assert disabled.audio and not disabled.audio.enabled
    assert disabled.settings(tmp_path, MAPPING).meta_media_token == ""
    assert configure_audio(disabled, runtime, media_token="") == state
    disabled_whatsapp = state.disable_whatsapp()
    assert disabled_whatsapp.audio and not disabled_whatsapp.audio.enabled
    assert (
        disabled_whatsapp.configure_whatsapp(PHONE, "", allow_public=True).audio
        == disabled_whatsapp.audio
    )
    assert state.disable_whatsapp(forget=True).audio is None
    assert state.disable_audio(forget=True).audio is None
    assert (
        state.configure_whatsapp("987654321098765", APP_SECRET, allow_public=True).audio
        is None
    )
    assert (
        state.configure_whatsapp(
            PHONE, "different-synthetic-meta-app-secret", allow_public=True
        ).audio
        is None
    )


def test_invalid_audio_paths_token_and_credential_reuse(
    runtime: tuple[str, str],
) -> None:
    state = base()
    for override in (
        {"python": "relative.exe"},
        {"model_dir": "missing"},
        {"graph_version": "vXX.X"},
        {"media_token": ""},
        {"media_token": state.ingress_secret},
        {"media_token": APP_SECRET},
    ):
        with pytest.raises(ValueError):
            configure_audio(state, runtime, **override)
    with pytest.raises(ValueError):
        configure_audio(DesktopState.initial(), runtime)


def test_remote_speech_consent_limits_and_key_binding(
    tmp_path: Path,
    runtime: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = base()
    with pytest.raises(ValueError):
        remote(state, runtime)
    state = state.configure_budget(
        DesktopBudget(ai_daily_call_limit=2, ai_monthly_call_limit=20)
    )
    with pytest.raises(ValueError):
        remote(state, runtime, allow_remote=False)
    with pytest.raises(ValueError):
        remote(state, runtime, api_key=MEDIA)
    state = remote(state, runtime)
    assert state.audio and state.audio.remote
    assert state.settings(tmp_path, MAPPING).audio_allow_cloud
    assert state.settings(tmp_path, MAPPING).audio_api_key == SPEECH_KEY
    assert remote(state, runtime, api_key="", media_token="") == state
    with pytest.raises(ValueError):
        remote(state, runtime, api_model="gemini-other", api_key="")
    with pytest.raises(ValueError):
        remote(
            state,
            runtime,
            engine="azure_speech",
            azure_resource="synthetic-speech",
            api_model="",
            api_key="",
        )
    azure = remote(
        state,
        runtime,
        engine="azure_speech",
        azure_resource="synthetic-speech",
        api_model="",
        api_key="synthetic-azure-speech-key",
    )
    monkeypatch.setenv(INGRESS_KEY, azure.ingress_secret)
    azure.settings(tmp_path, MAPPING).validate_audio()
    with pytest.raises(ValueError):
        remote(
            azure,
            runtime,
            engine="azure_speech",
            azure_resource="different-resource",
            api_model="",
            api_key="",
        )
    with pytest.raises(ValueError):
        state.configure_budget(DesktopBudget())
    assert (
        state.disable_audio().configure_budget(DesktopBudget()).budget
        == DesktopBudget()
    )
    local = configure_audio(state, runtime, media_token="")
    assert local.audio and not local.audio.remote and not local.audio.api_key
    assert not local.settings(tmp_path, MAPPING).audio_allow_cloud


def test_audio_enabled_ingests_pending_media_without_external_calls(
    tmp_path: Path,
    runtime: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = configure_audio(base(), runtime)
    settings = state.settings(tmp_path, MAPPING)
    create_examples(settings.data)
    monkeypatch.setenv(INGRESS_KEY, state.ingress_secret)
    app = create_app(settings, start_worker=False)
    body = json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "metadata": {"phone_number_id": PHONE},
                                "messages": [
                                    {
                                        "id": "test-audio",
                                        "from": "555000000",
                                        "timestamp": str(int(time.time())),
                                        "type": "audio",
                                        "audio": {"id": "456"},
                                    }
                                ],
                            },
                        }
                    ]
                }
            ],
        }
    ).encode()
    signature = (
        "sha256=" + hmac.new(APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    )
    with TestClient(app) as client:
        for _ in range(2):
            assert (
                client.post(
                    "/webhook", content=body, headers={"X-Hub-Signature-256": signature}
                ).status_code
                == 200
            )
    rows = app.state.store.list_rows("SELECT media_id, phone_id FROM audio_messages")
    assert len(rows) == 1
    assert rows[0]["media_id"] == "456" and rows[0]["phone_id"] == PHONE
