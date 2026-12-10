"""Offline regression tests for optional WhatsApp audio boundaries."""

import base64
import hashlib
import hmac
import io
import json
import subprocess
import time
import wave
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.audio import (
    download_audio,
    transcribe_azure_speech,
    transcribe_gemini,
    transcribe_local,
    transcribe_with_contrast,
)
from app.domain import Order
from app.excel import read_catalog, read_mapping
from app.main import create_app
from app.observability import Telemetry
from app.security import InferenceBudgetExceeded
from app.settings import Settings
from app.sources import AUDIO_PENDING_TEXT, AudioMessage, JsonSource, WhatsAppSource
from app.store import Store
from app.worker import process_one
from scripts.demo import create_examples


def event_payload() -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": "123"},
                            "messages": [
                                {
                                    "type": "audio",
                                    "id": "m1",
                                    "from": "sender",
                                    "timestamp": "100",
                                    "audio": {
                                        "id": "456",
                                        "url": "https://untrusted.invalid/audio",
                                    },
                                },
                                {
                                    "type": "text",
                                    "id": "m2",
                                    "from": "sender",
                                    "timestamp": "100",
                                    "text": {"body": "Y dos cajas"},
                                },
                            ],
                        },
                    }
                ]
            }
        ],
    }


def test_disabled_audio_is_ignored_and_enabled_preserves_event_order() -> None:
    source = WhatsAppSource("whatsapp", "123", legacy=True)
    payload = event_payload()
    assert source.messages(payload) == [("m2", "sender", "Y dos cajas", 100)]
    assert source.events(payload) == [
        AudioMessage("m1", "sender", 100, "456", "123"),
        ("m2", "sender", "Y dos cajas", 100),
    ]
    assert WhatsAppSource("other", "789").events(payload) == []


def test_json_bridge_rejects_audio_fields() -> None:
    with pytest.raises(ValueError):
        JsonSource("bridge").messages(
            {"messages": [{"id": "1", "sender": "s", "audio": "456", "timestamp": 1}]}
        )


def test_durable_audio_deduplication_and_retry(tmp_path: Path) -> None:
    store = Store(tmp_path / "orders.sqlite3")
    events = WhatsAppSource("whatsapp", "123", legacy=True).events(event_payload())
    assert store.ingest_whatsapp(events) == 2
    assert store.ingest_whatsapp(events) == 0
    job = store.claim(0, 0, 30)
    assert job is not None
    assert store.context(job)[1][0]["text"] == AUDIO_PENDING_TEXT
    assert store.audio_for_job(job["id"])[0]["media_id"] == "456"
    store.recover()
    retry = store.claim(0, 0, 30)
    assert retry is not None and retry["id"] == job["id"]
    with pytest.raises(ValueError):
        store.complete_audio(job, "m1", "456", "stale")
    store.complete_audio(retry, "m1", "456", "Tres tomates")
    assert store.context(retry)[1][0]["text"] == "Tres tomates"
    assert store.audio_for_job(retry["id"])[0]["media_id"] is None
    assert store.ingest_whatsapp(events) == 0


def _handler(
    url: str = "https://lookaside.fbsbx.com/whatsapp_business/attachments/?id=456",
    *,
    bad_hash: bool = False,
    redirect: bool = False,
) -> httpx.MockTransport:
    data = b"OggS synthetic bytes, not a decoded recording"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer synthetic"
        if request.url.host == "graph.facebook.com":
            assert request.url.params["phone_number_id"] == "123"
            metadata = {
                "id": "456",
                "mime_type": "audio/ogg; codecs=opus",
                "file_size": len(data),
                "sha256": hashlib.sha256(b"bad" if bad_hash else data).hexdigest(),
                "url": url,
            }
            return httpx.Response(
                200, stream=httpx.ByteStream(json.dumps(metadata).encode())
            )
        assert request.url.host == "lookaside.fbsbx.com"
        if redirect:
            return httpx.Response(
                302, headers={"Location": "https://untrusted.invalid/"}
            )
        return httpx.Response(200, stream=httpx.ByteStream(data))

    return httpx.MockTransport(handler)


def test_download_fixed_meta_hosts_and_digest() -> None:
    with httpx.Client(transport=_handler()) as client:
        data = download_audio(
            client, "456", "123", "v99.0", "synthetic", time.monotonic() + 10
        )
    assert data.startswith(b"OggS")


@pytest.mark.parametrize(
    "transport",
    [
        _handler("https://untrusted.invalid/whatsapp_business/attachments/?id=456"),
        _handler("https://lookaside.fbsbx.com@untrusted.invalid/?id=456"),
        _handler(bad_hash=True),
        _handler(redirect=True),
    ],
)
def test_download_rejects_unsafe_media(transport: httpx.MockTransport) -> None:
    with httpx.Client(transport=transport, follow_redirects=True) as client:
        with pytest.raises(ValueError):
            download_audio(
                client, "456", "123", "v99.0", "synthetic", time.monotonic() + 10
            )


def _settings(tmp_path: Path) -> Settings:
    create_examples(tmp_path)
    python = tmp_path / "fake-python"
    python.touch()
    model = tmp_path / "model"
    model.mkdir()
    for name in ("config.json", "model.bin", "tokenizer.json"):
        (model / name).touch()
    return Settings(
        data=tmp_path,
        admin_password="test-password-not-for-production",
        csrf_secret="c" * 32,
        meta_secret="synthetic-secret",
        meta_verify="synthetic-verify",
        meta_phone_id="123",
        whatsapp_audio_sources='["whatsapp"]',
        meta_media_token="synthetic-token",
        meta_graph_version="v99.0",
        audio_python=str(python),
        audio_model_dir=str(model),
        api_key="mock",
        demo=False,
        auto_accept=True,
        output_format="json",
        debounce=0,
        max_wait=0,
        max_attempts=1,
    )


def test_signed_webhook_only_persists_audio(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    app = create_app(settings, start_worker=False)
    body = json.dumps(event_payload()).encode()
    signature = (
        "sha256="
        + hmac.new(settings.meta_secret.encode(), body, hashlib.sha256).hexdigest()
    )
    with TestClient(app) as client:
        assert client.post("/webhook", content=body).status_code == 403
        for _ in range(2):
            response = client.post(
                "/webhook",
                content=body,
                headers={"X-Hub-Signature-256": signature},
            )
            assert response.status_code == 200
    store = app.state.store
    assert len(store.list_rows("SELECT id FROM messages")) == 2
    assert len(store.list_rows("SELECT message_id FROM audio_messages")) == 1
    assert (
        store.list_rows("SELECT text FROM messages WHERE id='m1'")[0]["text"]
        == AUDIO_PENDING_TEXT
    )


def test_audio_worker_masks_transcript_and_forces_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    store = Store(tmp_path / "orders.sqlite3")
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    store.ingest_whatsapp(
        [
            AudioMessage("m1", "sender", 100, "456", "123"),
            ("m2", "sender", "Gracias", 101),
        ]
    )
    calls = []

    def transcribe(
        config: Settings, media_id: str, phone_id: str, deadline: float
    ) -> str:
        assert config is settings
        assert (media_id, phone_id) == ("456", "123")
        assert deadline > time.monotonic()
        calls.append(media_id)
        return "Ponme 2 kg de patata. Correo: synthetic@example.com"

    def generate(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert "synthetic@example.com" not in payload["input"]
        assert "[PII_EMAIL_" in payload["input"]
        assert "2 kg de patata" in payload["input"]
        assert "Gracias" in payload["input"]
        assert AUDIO_PENDING_TEXT not in payload["input"]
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
                "usage": {"input_tokens": 10, "output_tokens": 10},
            },
        )

    monkeypatch.setattr("app.worker.transcribe_whatsapp", transcribe)
    with httpx.Client(transport=httpx.MockTransport(generate)) as client:
        assert process_one(store, settings, catalog, client)
        job = store.list_rows("SELECT * FROM jobs")[0]
        assert job["state"] == "review"
        assert job["proposed"] is not None
        assert "audio" in job["issues"]
        assert store.list_rows("SELECT id FROM orders") == []
        with pytest.raises(ValueError, match="Resolve all pending messages"):
            store.export_rows(None)
        assert store.audio_for_job(job["id"])[0]["media_id"] is None
        store.reprocess(job["id"], 0, "operator")
        assert process_one(store, settings, catalog, client)
    assert calls == ["456"]
    job = store.list_rows("SELECT * FROM jobs")[0]
    assert job["state"] == "review"
    store.resolve(
        job["id"],
        Order.model_validate_json(job["proposed"]),
        "operator",
        revision=job["review_revision"],
    )
    assert len(store.export_rows(None)) == 1


@pytest.mark.parametrize("enabled", [False, True])
def test_unresolved_audio_never_reaches_order_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    settings = _settings(tmp_path)
    if not enabled:
        settings = replace(settings, whatsapp_audio_sources="[]")
    store = Store(tmp_path / "orders.sqlite3")
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    store.ingest_whatsapp([AudioMessage("m", "sender", 100, "456", "123")])
    called = []

    def fail_transcription(
        config: Settings, media_id: str, phone_id: str, deadline: float
    ) -> str:
        called.append(media_id)
        raise ValueError("Synthetic media failure")

    def unexpected_provider(request: httpx.Request) -> httpx.Response:
        pytest.fail("The order model must not receive an unresolved audio batch")

    monkeypatch.setattr("app.worker.transcribe_whatsapp", fail_transcription)
    with httpx.Client(transport=httpx.MockTransport(unexpected_provider)) as client:
        assert process_one(store, settings, catalog, client)
    assert called == (["456"] if enabled else [])
    job = store.list_rows("SELECT * FROM jobs")[0]
    assert job["state"] == "review"
    assert store.audio_for_job(job["id"])[0]["media_id"] == "456"
    store.resolve(job["id"], None, "operator")
    assert store.audio_for_job(job["id"])[0]["media_id"] is None


def test_transcriber_environment_excludes_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-key")
    monkeypatch.setenv("AUDIO_API_KEY", "synthetic-speech-key")
    monkeypatch.setenv("META_MEDIA_ACCESS_TOKEN", "synthetic-token")
    monkeypatch.setenv("HTTPS_PROXY", "https://example.invalid")

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        assert command[0] == settings.audio_python
        assert command[1] == "-I"
        assert kwargs["input"] == b"OggS fake"
        env = kwargs["env"]
        assert "OPENAI_API_KEY" not in env
        assert "AUDIO_API_KEY" not in env
        assert "META_MEDIA_ACCESS_TOKEN" not in env
        assert "HTTPS_PROXY" not in env
        assert env["HF_HUB_OFFLINE"] == "1"
        return subprocess.CompletedProcess(
            command, 0, stdout=json.dumps("Dos cajas").encode()
        )

    monkeypatch.setattr("app.audio.subprocess.run", run)
    assert (
        transcribe_local(settings, b"OggS fake", time.monotonic() + 10) == "Dos cajas"
    )


def test_only_configured_whatsapp_sources_can_enable_audio(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.validate()
    with pytest.raises(ValueError):
        replace(settings, whatsapp_audio_sources='["unknown"]').validate()
    with pytest.raises(ValueError):
        replace(settings, meta_media_token="").validate()
    replace(settings, whatsapp_audio_sources="[]", meta_media_token="").validate()


def test_parakeet_requires_its_own_model_files(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    parakeet = replace(settings, audio_engine="parakeet")
    with pytest.raises(ValueError, match="audio setup"):
        parakeet.validate()
    for name in (
        "encoder.int8.onnx",
        "decoder.int8.onnx",
        "joiner.int8.onnx",
        "tokens.txt",
    ):
        (Path(settings.audio_model_dir) / name).touch()
    parakeet.validate()
    with pytest.raises(ValueError, match="AUDIO_ENGINE"):
        replace(settings, audio_engine="unknown").validate()
    replace(settings, whatsapp_audio_sources="[]", audio_engine="unknown").validate()


def test_explicit_engine_reaches_only_local_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = replace(
        _settings(tmp_path), audio_engine="parakeet", audio_preprocess="denoise"
    )

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        assert command[-5:] == [
            settings.audio_model_dir,
            "es",
            "parakeet",
            "--profile",
            "denoise",
        ]
        assert kwargs["input"] == b"OggS fake"
        return subprocess.CompletedProcess(command, 0, stdout=b'"Dos cajas"')

    monkeypatch.setattr("app.audio.subprocess.run", run)
    assert (
        transcribe_local(settings, b"OggS fake", time.monotonic() + 10) == "Dos cajas"
    )


def test_audio_preprocess_opt_in_and_validation(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    assert settings.audio_preprocess == "raw"
    replace(settings, audio_preprocess="standard").validate()
    replace(settings, audio_preprocess="denoise").validate()
    replace(settings, audio_preprocess="dehum").validate()
    with pytest.raises(ValueError, match="AUDIO_PREPROCESS"):
        replace(settings, audio_preprocess="unknown").validate()
    replace(
        settings, whatsapp_audio_sources="[]", audio_preprocess="unknown"
    ).validate()


def _gemini_settings(tmp_path: Path) -> Settings:
    return replace(
        _settings(tmp_path),
        audio_engine="gemini",
        audio_allow_cloud=True,
        audio_api_model="gemini-test",
        audio_api_key="synthetic-audio-api-key",
        audio_model_dir="",
        ai_daily_call_limit=10,
        ai_monthly_call_limit=100,
    )


def _wav() -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(16_000)
        file.writeframes(b"\x00\x01" * 160)
    return output.getvalue()


def _gemini_payload(text: str = "Dos cajas de leche") -> dict:
    return {
        "candidates": [
            {
                "finishReason": "STOP",
                "content": {
                    "parts": [
                        {"thought": True, "text": "Not part of the transcript"},
                        {"text": json.dumps({"transcript": text})},
                    ]
                },
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 123,
            "candidatesTokenCount": 9,
            "thoughtsTokenCount": 5,
            "totalTokenCount": 137,
        },
    }


def test_gemini_audio_configuration_is_independent_and_opt_in(tmp_path: Path) -> None:
    settings = _gemini_settings(tmp_path)
    settings.validate()
    assert settings.audio_api_key not in repr(settings)
    for changes in (
        {"audio_allow_cloud": False},
        {"audio_api_key": ""},
        {"audio_api_key": settings.meta_media_token},
        {"audio_api_key": settings.api_key},
        {"audio_api_model": "gemini-test/../../unsafe"},
        {"audio_preprocess": "denoise"},
        {"ai_daily_call_limit": 0},
        {"ai_monthly_call_limit": 0},
        {"audio_python": ""},
    ):
        with pytest.raises(ValueError):
            replace(settings, **changes).validate()
    replace(settings, whatsapp_audio_sources="[]", audio_allow_cloud=False).validate()


def test_gemini_audio_request_and_usage(tmp_path: Path) -> None:
    settings = _gemini_settings(tmp_path)
    wav = _wav()

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "gemini-test:generateContent"
        )
        assert request.headers["x-goog-api-key"] == settings.audio_api_key
        assert "Authorization" not in request.headers
        body = json.loads(request.content)
        assert (
            base64.b64decode(body["contents"][0]["parts"][1]["inlineData"]["data"])
            == wav
        )
        assert body["contents"][0]["parts"][1]["inlineData"]["mimeType"] == "audio/wav"
        assert body["generationConfig"]["maxOutputTokens"] == 4096
        assert "tools" not in body
        assert settings.meta_media_token.encode() not in request.content
        return httpx.Response(
            200, stream=httpx.ByteStream(json.dumps(_gemini_payload()).encode())
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        text, usage = transcribe_gemini(client, settings, wav, time.monotonic() + 10)
    assert text == "Dos cajas de leche"
    assert usage == {"input_tokens": 123, "output_tokens": 14}


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"promptFeedback": {"blockReason": "SAFETY"}},
        {"candidates": [{"finishReason": "MAX_TOKENS"}]},
        _gemini_payload(""),
        _gemini_payload("[inaudible]"),
    ],
)
def test_gemini_rejects_unusable_response(tmp_path: Path, payload: dict) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, stream=httpx.ByteStream(json.dumps(payload).encode())
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValueError):
            transcribe_gemini(
                client, _gemini_settings(tmp_path), _wav(), time.monotonic() + 10
            )


def test_gemini_rejects_invalid_wav_disabled_and_redirect(tmp_path: Path) -> None:
    settings = _gemini_settings(tmp_path)
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(302, headers={"Location": "https://untrusted.invalid/"})

    with httpx.Client(
        transport=httpx.MockTransport(handler), follow_redirects=True
    ) as client:
        for config, data in (
            (replace(settings, audio_allow_cloud=False), _wav()),
            (settings, b"not a wav"),
            (replace(settings, audio_api_model="gemini-evil/unsafe"), _wav()),
        ):
            with pytest.raises(ValueError):
                transcribe_gemini(client, config, data, time.monotonic() + 10)
        assert not calls
        with pytest.raises(ValueError):
            transcribe_gemini(client, settings, _wav(), time.monotonic() + 10)
    assert calls == ["generativelanguage.googleapis.com"]


@pytest.mark.parametrize("exhausted", [False, True])
def test_gemini_audio_reserves_shared_budget_and_retains_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exhausted: bool
) -> None:
    settings = replace(
        _gemini_settings(tmp_path), ai_daily_call_limit=1, ai_monthly_call_limit=1
    )
    store = Store(tmp_path / "orders.sqlite3")
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    store.ingest_whatsapp([AudioMessage("m", "sender", 100, "456", "123")])
    calls = []
    if exhausted:
        assert store.reserve_inference(1, 1, 0, 0)

    def transcribe(
        config: Settings, media_id: str, phone_id: str, deadline: float
    ) -> tuple[str, dict]:
        calls.append(media_id)
        return "Dos cajas", {"input_tokens": 123, "output_tokens": 14}

    def unexpected_provider(request: httpx.Request) -> httpx.Response:
        pytest.fail("No extraction call remains in the configured budget")

    monkeypatch.setattr("app.worker.transcribe_whatsapp_api", transcribe)
    with httpx.Client(transport=httpx.MockTransport(unexpected_provider)) as client:
        assert process_one(store, settings, catalog, client)
    job = store.list_rows("SELECT * FROM jobs")[0]
    assert job["state"] == "queued"
    assert store.operational_counts()["inference_pause"]["category"] == "budget"
    assert calls == ([] if exhausted else ["456"])
    assert store.audio_for_job(job["id"])[0]["media_id"] == (
        "456" if exhausted else None
    )
    usage = store.list_rows("SELECT model,input_tokens,output_tokens FROM usage")
    assert len(usage) == (0 if exhausted else 1)
    if usage:
        assert usage[0]["model"] == "audio:gemini-test"
        assert usage[0]["input_tokens"] == 123
        assert usage[0]["output_tokens"] == 14


def test_gemini_failure_never_falls_back_to_local_or_extracts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _gemini_settings(tmp_path)
    store = Store(tmp_path / "orders.sqlite3")
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    store.ingest_whatsapp([AudioMessage("m", "sender", 100, "456", "123")])

    def fail_api(
        config: Settings, media_id: str, phone_id: str, deadline: float
    ) -> tuple[str, dict]:
        raise ValueError("Synthetic cloud failure")

    def unexpected_local(
        config: Settings, media_id: str, phone_id: str, deadline: float
    ) -> str:
        pytest.fail("No silent fallback to the local engine")

    def unexpected_provider(request: httpx.Request) -> httpx.Response:
        pytest.fail("Unresolved audio must not reach extraction")

    monkeypatch.setattr("app.worker.transcribe_whatsapp_api", fail_api)
    monkeypatch.setattr("app.worker.transcribe_whatsapp", unexpected_local)
    with httpx.Client(transport=httpx.MockTransport(unexpected_provider)) as client:
        assert process_one(store, settings, catalog, client)
    job = store.list_rows("SELECT * FROM jobs")[0]
    assert job["state"] == "review"
    assert store.audio_for_job(job["id"])[0]["media_id"] == "456"
    assert store.list_rows("SELECT calls FROM inference_calls")[0]["calls"] == 1


def _contrast_settings(tmp_path: Path) -> Settings:
    settings = _settings(tmp_path)
    model = tmp_path / "second-model"
    model.mkdir()
    for name in ("config.json", "model.bin", "tokenizer.json"):
        (model / name).touch()
    return replace(
        settings,
        audio_secondary_engine="whisper",
        audio_secondary_model_dir=str(model),
    )


def test_contrast_configuration_is_optional(tmp_path: Path) -> None:
    settings = _contrast_settings(tmp_path)
    settings.validate()
    for changes in (
        {"audio_secondary_model_dir": settings.audio_model_dir},
        {"audio_secondary_engine": "unknown"},
        {"audio_secondary_policy": "unknown"},
        {"audio_language": "en"},
        {"audio_secondary_engine": "gemini"},
    ):
        with pytest.raises(ValueError):
            replace(settings, **changes).validate()
    replace(
        settings, audio_secondary_engine="", audio_secondary_policy="bad"
    ).validate()
    replace(
        settings, whatsapp_audio_sources="[]", audio_secondary_engine="bad"
    ).validate()


@pytest.mark.parametrize(
    ("policy", "primary", "alternate", "expected", "count"),
    [
        ("always", "45 no, 30 minutos", "45 minutos", "critical_disagreement", 2),
        ("always", "Dos cajas", "2 cajas", "lexical_agreement", 2),
        ("always", "informe Alba", "informe Alma", "disagreement", 2),
        ("always", "dos cajas", None, "unavailable", 2),
        ("risk", "Buenos días", "Buenos días", "skipped", 1),
        ("risk", "2 cajas", "3 cajas", "critical_disagreement", 2),
        (
            "risk",
            "entrega leche",
            "entrega dos cajas de leche",
            "critical_disagreement",
            2,
        ),
    ],
)
def test_sequential_contrast_never_rewrites_primary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    policy: str,
    primary: str,
    alternate: str | None,
    expected: str,
    count: int,
) -> None:
    settings = replace(_contrast_settings(tmp_path), audio_secondary_policy=policy)
    calls = []

    def recognize(config: Settings, data: bytes, deadline: float) -> str:
        assert data == b"OggS note"
        calls.append(config.audio_model_dir)
        if len(calls) == 1:
            return primary
        if alternate is None:
            raise TimeoutError("Synthetic failure")
        return alternate

    def unexpected_reservation() -> None:
        pytest.fail("Local models must not consume API calls")

    def unexpected_usage(model: str, usage: dict) -> None:
        pytest.fail("Local models must not record cloud usage")

    monkeypatch.setattr("app.audio.transcribe_local", recognize)
    result = transcribe_with_contrast(
        settings,
        b"OggS note",
        time.monotonic() + 10,
        unexpected_reservation,
        unexpected_usage,
    )
    assert result.primary == primary
    assert result.status == expected
    assert result.alternate == (alternate if count == 2 else None)
    assert (
        calls
        == [
            settings.audio_model_dir,
            settings.audio_secondary_model_dir,
        ][:count]
    )


@pytest.mark.parametrize(
    "allowed,budget,primary_ok",
    [(False, True, True), (True, False, True), (True, True, False), (True, True, True)],
)
def test_cloud_contrast_requires_explicit_opt_in_budget_and_primary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    allowed: bool,
    budget: bool,
    primary_ok: bool,
) -> None:
    settings = replace(
        _settings(tmp_path),
        audio_secondary_engine="gemini",
        audio_allow_cloud=allowed,
        audio_api_model="gemini-test",
        audio_api_key="synthetic-audio-api-key",
        ai_daily_call_limit=10,
        ai_monthly_call_limit=100,
    )
    calls = []

    def local(config: Settings, data: bytes, deadline: float) -> str:
        calls.append("local")
        if not primary_ok:
            raise ValueError("Synthetic local failure")
        return "dos cajas"

    def reserve() -> None:
        calls.append("reserve")
        if not budget:
            raise InferenceBudgetExceeded

    def remote(config: Settings, data: bytes, deadline: float) -> tuple[str, dict]:
        assert config.audio_engine == "gemini"
        assert data == b"OggS note"
        calls.append("remote")
        return "tres cajas", {"input_tokens": 10, "output_tokens": 1}

    def usage(model: str, counts: dict) -> None:
        assert model == "audio:gemini-test"
        assert counts == {"input_tokens": 10, "output_tokens": 1}
        calls.append("usage")

    monkeypatch.setattr("app.audio.transcribe_local", local)
    monkeypatch.setattr("app.audio.transcribe_remote", remote)
    if not primary_ok:
        with pytest.raises(ValueError):
            transcribe_with_contrast(
                settings, b"OggS note", time.monotonic() + 10, reserve, usage
            )
        assert calls == ["local"]
        return
    result = transcribe_with_contrast(
        settings, b"OggS note", time.monotonic() + 10, reserve, usage
    )
    if allowed and budget:
        assert calls == ["local", "reserve", "remote", "usage"]
        assert result.status == "critical_disagreement"
    else:
        assert calls == (["local", "reserve"] if allowed else ["local"])
        assert result.status == "unavailable"
    assert result.primary == "dos cajas"


def test_contrast_is_durable_private_and_visible_in_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.audio import AudioContrast

    settings = replace(
        _contrast_settings(tmp_path),
        site_api_token="s" * 32,
        site_api_allow_orders=True,
    )
    app = create_app(settings, start_worker=False)
    store = app.state.store
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    store.ingest_whatsapp([AudioMessage("m", "sender", 100, "456", "123")])
    calls = []

    def transcribe(*args: object) -> AudioContrast:
        calls.append(1)
        return AudioContrast(
            "Ponme 2 kg de patata",
            "Ponme 3 kg de patata <script>alternate-only</script>",
            "critical_disagreement",
            "whisper",
            "whisper",
        )

    def extract(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert "Ponme 2 kg de patata" in body["input"]
        assert "alternate-only" not in body["input"]
        result = {
            "intent": "new",
            "operations": [
                {
                    "action": "add",
                    "product": "patata",
                    "quantity": "2",
                    "unit": "kg",
                    "evidence": "Ponme 2 kg de patata",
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
                "usage": {"input_tokens": 10, "output_tokens": 10},
            },
        )

    monkeypatch.setattr("app.worker.transcribe_whatsapp_contrast", transcribe)
    with httpx.Client(transport=httpx.MockTransport(extract)) as client:
        assert process_one(store, settings, catalog, client)
        job = store.list_rows("SELECT * FROM jobs")[0]
        assert job["state"] == "review"
        assert job["proposed"] is not None
        assert "Transcriptores discrepantes" in job["issues"]
        assert store.context(job)[1][0]["text"] == "Ponme 2 kg de patata"
        assert store.audio_for_job(job["id"])[0]["media_id"] is None
        rows = store.audio_contrasts(job["id"])
        assert rows[0]["status"] == "critical_disagreement"
        assert "alternate-only" in rows[0]["alternate_text"]
        store.reprocess(job["id"], job["review_revision"], "operator")
        assert process_one(store, settings, catalog, client)
    assert calls == [1]
    job = store.list_rows("SELECT * FROM jobs")[0]
    assert "Transcriptores discrepantes" in job["issues"]
    assert store.list_rows("SELECT id FROM orders") == []
    with TestClient(app) as client:
        assert client.get(f"/reviews/{job['id']}").status_code == 401
        result = client.get(
            f"/reviews/{job['id']}",
            auth=(settings.admin_user, settings.admin_password),
        )
        assert result.status_code == 200
        assert "Ver transcripción alternativa" in result.text
        assert "&lt;script&gt;alternate-only&lt;/script&gt;" in result.text
        assert "<script>alternate-only</script>" not in result.text
        url = f"/api/v1/reviews/{job['id']}"
        assert client.get(url).status_code == 401
        result = client.get(
            url, headers={"Authorization": f"Bearer {settings.site_api_token}"}
        )
        assert result.status_code == 200
        evidence = result.json()["messages"][0]
        assert evidence["text"] == "Ponme 2 kg de patata"
        assert set(evidence["contrast"]) == {
            "alternate_text",
            "status",
            "primary_engine",
            "secondary_engine",
        }
        assert "alternate-only" in evidence["contrast"]["alternate_text"]
    store.resolve(
        job["id"],
        Order.model_validate_json(job["proposed"]),
        "operator",
        revision=job["review_revision"],
    )
    with store.tx(True) as db:
        db.execute(
            "UPDATE jobs SET finished=? WHERE id=?",
            (time.time() - 172800, job["id"]),
        )
    store.purge_processed_text(1)
    assert store.audio_contrasts(job["id"])[0]["alternate_text"] is None


def _azure_settings(tmp_path: Path) -> Settings:
    return replace(
        _gemini_settings(tmp_path),
        audio_engine="azure_speech",
        audio_azure_resource="synthetic-speech",
        audio_api_model="",
    )


def test_azure_speech_opt_in_and_multipart_request(tmp_path: Path) -> None:
    settings = _azure_settings(tmp_path)
    settings.validate()
    for changes in (
        {"audio_allow_cloud": False},
        {"audio_azure_resource": "evil.invalid/path"},
        {"audio_api_key": settings.meta_media_token},
        {"ai_daily_call_limit": 0},
    ):
        with pytest.raises(ValueError):
            replace(settings, **changes).validate()
    wav = _wav()

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == (
            "https://synthetic-speech.cognitiveservices.azure.com/"
            "speechtotext/transcriptions:transcribe?api-version=2025-10-15"
        )
        assert request.headers["Ocp-Apim-Subscription-Key"] == settings.audio_api_key
        assert "Authorization" not in request.headers
        assert request.headers["Content-Type"].startswith("multipart/form-data;")
        assert wav in request.content
        assert b'"locales": ["es-ES"]' in request.content
        assert b'"profanityFilterMode": "None"' in request.content
        assert settings.meta_media_token.encode() not in request.content
        return httpx.Response(
            200,
            stream=httpx.ByteStream(
                b'{"combinedPhrases":[{"text":"Dos cajas de leche"}]}'
            ),
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        text, usage = transcribe_azure_speech(
            client, settings, wav, time.monotonic() + 10
        )
    assert text == "Dos cajas de leche"
    assert usage == {"input_tokens": 0, "output_tokens": 0}


@pytest.mark.parametrize(
    ("status", "payload"),
    [
        (302, {}),
        (429, {}),
        (200, {"combinedPhrases": []}),
        (200, {"combinedPhrases": [{"text": ""}]}),
        (200, {"combinedPhrases": [{"channel": 1, "text": "Other channel"}]}),
    ],
)
def test_azure_speech_rejects_unusable_results(
    tmp_path: Path, status: int, payload: dict
) -> None:
    settings = _azure_settings(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "synthetic-speech.cognitiveservices.azure.com"
        return httpx.Response(
            status,
            headers={"Location": "https://untrusted.invalid/"},
            stream=httpx.ByteStream(json.dumps(payload).encode()),
        )

    with httpx.Client(
        transport=httpx.MockTransport(handler), follow_redirects=True
    ) as client:
        with pytest.raises(ValueError):
            transcribe_azure_speech(client, settings, _wav(), time.monotonic() + 10)


def test_contrast_does_not_hide_database_reservation_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3

    settings = replace(
        _settings(tmp_path),
        audio_secondary_engine="gemini",
        audio_allow_cloud=True,
        audio_api_model="gemini-test",
        audio_api_key="synthetic-audio-api-key",
        ai_daily_call_limit=10,
        ai_monthly_call_limit=100,
    )
    monkeypatch.setattr("app.audio.transcribe_local", lambda *_: "dos cajas")

    def reserve() -> None:
        raise sqlite3.OperationalError("Synthetic database failure")

    def unexpected(*args: object) -> None:
        pytest.fail("No remote request or usage after a database failure")

    monkeypatch.setattr("app.audio.transcribe_remote", unexpected)
    with pytest.raises(sqlite3.OperationalError):
        transcribe_with_contrast(
            settings, b"OggS note", time.monotonic() + 10, reserve, unexpected
        )


def test_azure_auto_locale_omits_locale_property(tmp_path: Path) -> None:
    settings = replace(_azure_settings(tmp_path), audio_language="auto")

    def handler(request: httpx.Request) -> httpx.Response:
        assert b'"locales"' not in request.content
        assert b'"profanityFilterMode": "None"' in request.content
        return httpx.Response(
            200,
            stream=httpx.ByteStream(
                b'{"combinedPhrases":[{"text":"Dos cajas de leche"}]}'
            ),
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        text, _ = transcribe_azure_speech(
            client, settings, _wav(), time.monotonic() + 10
        )
    assert text == "Dos cajas de leche"


def test_audio_heartbeat_allows_bounded_processing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [1000.0]
    monkeypatch.setattr("app.observability.time.monotonic", lambda: clock[0])
    telemetry = Telemetry()
    telemetry.tick("processing", timeout_seconds=255)
    clock[0] += 200
    assert telemetry.snapshot()["worker_ready"]
    clock[0] += 56
    assert not telemetry.snapshot()["worker_ready"]
    telemetry.tick("idle")
    assert telemetry.snapshot()["worker_ready"]
    clock[0] += 181
    assert not telemetry.snapshot()["worker_ready"]


def test_experimental_cohere_configuration(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    cohere = replace(settings, audio_engine="cohere")
    with pytest.raises(ValueError, match="audio setup"):
        cohere.validate()
    (Path(cohere.audio_model_dir) / "cohere-transcribe-2-nano-q8_0.gguf").touch()
    cohere.validate()
    for changes in ({"audio_language": "en"}, {"audio_preprocess": "denoise"}):
        with pytest.raises(ValueError, match="Cohere"):
            replace(cohere, **changes).validate()
    replace(
        settings,
        audio_secondary_engine="cohere",
        audio_secondary_model_dir=cohere.audio_model_dir,
    ).validate()
    replace(
        cohere,
        audio_secondary_engine="whisper",
        audio_secondary_model_dir=settings.audio_model_dir,
    ).validate()


@pytest.mark.parametrize("during_next_note", [False, True])
def test_audio_time_slice_preserves_progress_and_retry_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, during_next_note: bool
) -> None:
    settings = _settings(tmp_path)
    store = Store(tmp_path / "orders.sqlite3")
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    store.ingest_whatsapp(
        [
            AudioMessage("m1", "sender", 100, "456", "123"),
            AudioMessage("m2", "sender", 101, "789", "123"),
        ]
    )
    clock = [0.0]
    calls = []
    monkeypatch.setattr("app.worker.time", SimpleNamespace(monotonic=lambda: clock[0]))

    def transcribe(
        config: Settings, media_id: str, phone_id: str, deadline: float
    ) -> str:
        calls.append(media_id)
        if media_id == "456":
            clock[0] = deadline - 1 if during_next_note else deadline
            return "Dos cajas"
        clock[0] = deadline
        raise subprocess.TimeoutExpired("synthetic-worker", 1)

    def unexpected_provider(request: httpx.Request) -> httpx.Response:
        pytest.fail("Pending audio must never reach extraction")

    monkeypatch.setattr("app.worker.transcribe_whatsapp", transcribe)
    with httpx.Client(transport=httpx.MockTransport(unexpected_provider)) as client:
        assert process_one(store, settings, catalog, client)
        job = store.list_rows("SELECT * FROM jobs")[0]
        assert job["state"] == "queued"
        assert job["attempts"] == job["audio_deferrals"] == 1
        assert [row["media_id"] for row in store.audio_for_job(job["id"])] == [
            None,
            "789",
        ]
        # A second deadline without any additional completed note must fail
        # normally, even when the previous time slice was not charged.
        assert process_one(store, settings, catalog, client)
    job = store.list_rows("SELECT * FROM jobs")[0]
    assert job["state"] == "review"
    assert job["attempts"] == 2
    assert job["audio_deferrals"] == 1
    assert calls == (["456", "789", "789"] if during_next_note else ["456", "789"])


def test_audio_deferral_requires_durable_progress(tmp_path: Path) -> None:
    store = Store(tmp_path / "orders.sqlite3")
    store.ingest_whatsapp(
        [
            AudioMessage("m1", "sender", 100, "456", "123"),
            AudioMessage("m2", "sender", 101, "789", "123"),
        ]
    )
    job = store.claim(0, 0, 30)
    assert job is not None
    assert not store.defer_audio(job, 2)
    store.complete_audio(job, "m1", "456", "Dos cajas")
    assert store.defer_audio(job, 2)
    resumed = store.claim(0, 0, 30)
    assert resumed is not None
    assert resumed["attempts"] == job["attempts"] + 1
    with pytest.raises(ValueError):
        store.complete_audio(job, "m2", "789", "stale")
    store.complete_audio(resumed, "m2", "789", "Tres cajas")
    assert not store.defer_audio(resumed, 1)


def test_expired_contrast_does_not_reserve_cloud_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = replace(
        _settings(tmp_path),
        audio_secondary_engine="gemini",
        audio_allow_cloud=True,
        audio_api_model="gemini-test",
        audio_api_key="synthetic-key",
    )
    deadline = time.monotonic() + 10

    def recognize(config: Settings, data: bytes, limit: float) -> str:
        assert limit == deadline
        return "Dos cajas"

    def unexpected_reservation() -> None:
        pytest.fail("Expired contrast must not reserve an API call")

    def unexpected_usage(model: str, usage: dict) -> None:
        pytest.fail("Expired contrast must not record API usage")

    monkeypatch.setattr("app.audio.transcribe_local", recognize)
    monkeypatch.setattr("app.audio.time", SimpleNamespace(monotonic=lambda: deadline))
    result = transcribe_with_contrast(
        settings, b"OggS note", deadline, unexpected_reservation, unexpected_usage
    )
    assert result.primary == "Dos cajas"
    assert result.alternate is None
    assert result.status == "unavailable"
