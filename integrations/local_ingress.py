"""Shared signed desktop ingress for user-selected local messages."""

import hashlib
import hmac
import json
import threading
from urllib.parse import urlsplit

import httpx

from app.sources import Incoming


class LocalIngressError(ValueError):
    """Fixed diagnostic without message content or credentials."""


def submit_messages(
    local: httpx.Client,
    address: str,
    secret: str,
    messages: list[Incoming],
    *,
    cancel: threading.Event | None = None,
) -> int:
    """Use the existing signed local desktop ingress; each send is idempotent."""
    parsed = urlsplit(address)
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port is None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise LocalIngressError("Email import must target the local desktop service.")
    count = 0
    for message in messages:
        if cancel is not None and cancel.is_set():
            raise LocalIngressError(
                f"Local import cancelled after {count} accepted messages; retry the selection safely."
            )
        body = json.dumps(
            {"messages": [message.model_dump()]}, ensure_ascii=False
        ).encode()
        if len(body) > 1_000_000:
            raise LocalIngressError(
                "A selected email exceeds the local ingestion limit."
            )
        signature = (
            "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        )
        try:
            response = local.post(
                address.rstrip("/") + "/ingest/desktop",
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Source-Signature": signature,
                },
                timeout=20,
                follow_redirects=False,
            )
            if response.status_code != 200 or response.json() != {"status": "ok"}:
                raise LocalIngressError(
                    "The local service did not accept the selected email."
                )
        except (httpx.HTTPError, ValueError):
            raise LocalIngressError(
                f"Local import interrupted after {count} accepted messages; retry the selection safely."
            ) from None
        count += 1
    return count
