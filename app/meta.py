"""Official Meta webhook parsing and signature verification."""

import hashlib
import hmac
import re
from collections.abc import Iterator


def valid_signature(body: bytes, signature: str, secret: str) -> bool:
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return bool(secret) and hmac.compare_digest(expected.encode(), signature.encode())


def _messages(payload: dict, phone_id: str) -> Iterator[dict]:
    if payload.get("object") != "whatsapp_business_account":
        return
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            if (
                change.get("field") != "messages"
                or value.get("metadata", {}).get("phone_number_id") != phone_id
            ):
                continue
            yield from value.get("messages", [])


def _parse(msg: dict, text: str) -> tuple[str, str, str, int]:
    mid, sender, stamp = msg["id"], msg["from"], msg["timestamp"]
    if not all(isinstance(v, str) for v in (mid, sender, text)):
        raise ValueError("Invalid message")
    if type(stamp) is not int and not (
        isinstance(stamp, str) and stamp.isascii() and stamp.isdecimal()
    ):
        raise ValueError("Invalid timestamp")
    return mid, sender, text, int(stamp)


def parse_messages(payload: dict, phone_id: str) -> list[tuple[str, str, str, int]]:
    return [
        _parse(msg, msg["text"]["body"])
        for msg in _messages(payload, phone_id)
        if msg.get("type") == "text"
    ]


def parse_audio_events(
    payload: dict, phone_id: str
) -> list[tuple[str, str, str, int, bool]]:
    """Preserve text/audio event order; never trust a webhook-supplied media URL."""
    events = []
    for msg in _messages(payload, phone_id):
        if msg.get("type") == "text":
            events.append((*_parse(msg, msg["text"]["body"]), False))
        elif msg.get("type") == "audio":
            media_id = msg["audio"]["id"]
            if not isinstance(media_id, str) or not re.fullmatch(
                r"[0-9]{1,32}", media_id
            ):
                raise ValueError("Invalid WhatsApp media ID")
            events.append((*_parse(msg, media_id), True))
    return events
