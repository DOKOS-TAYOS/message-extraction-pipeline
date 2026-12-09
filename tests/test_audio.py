"""Offline regression tests for optional WhatsApp audio boundaries."""

import hashlib
import json
import time

import httpx
import pytest

from app.audio import download_audio
from app.sources import AUDIO_PENDING_TEXT, AudioMessage, JsonSource, WhatsAppSource
from app.store import Store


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


def test_durable_audio_deduplication_and_retry(tmp_path) -> None:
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
