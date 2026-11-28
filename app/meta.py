"""Official Meta webhook parsing and signature verification."""

import hashlib
import hmac


def valid_signature(body: bytes, signature: str, secret: str) -> bool:
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return bool(secret) and hmac.compare_digest(expected.encode(), signature.encode())


def parse_messages(payload: dict, phone_id: str) -> list[tuple[str, str, str, int]]:
    messages = []
    if payload.get("object") != "whatsapp_business_account":
        return messages
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            if (
                change.get("field") != "messages"
                or value.get("metadata", {}).get("phone_number_id") != phone_id
            ):
                continue
            for msg in value.get("messages", []):
                if msg.get("type") == "text":
                    mid, sender, text, stamp = (
                        msg["id"],
                        msg["from"],
                        msg["text"]["body"],
                        msg["timestamp"],
                    )
                    if not all(isinstance(v, str) for v in (mid, sender, text)):
                        raise ValueError("Invalid text message")
                    if type(stamp) is not int and not (
                        isinstance(stamp, str) and stamp.isascii() and stamp.isdecimal()
                    ):
                        raise ValueError("Invalid timestamp")
                    messages.append((mid, sender, text, int(stamp)))
    return messages
