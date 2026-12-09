"""Bounded Meta media retrieval and optional local CPU transcription."""

import base64
import hashlib
import hmac
import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import httpx

if TYPE_CHECKING:
    from app.settings import Settings

MAX_AUDIO_BYTES = 4 * 1024 * 1024
AUDIO_BATCH_TIMEOUT = 240


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Audio processing deadline exceeded")
    return remaining


def _read(
    client: httpx.Client,
    url: str,
    token: str,
    deadline: float,
    limit: int,
    params: dict[str, str] | None = None,
) -> bytes:
    timeout = min(10.0, _remaining(deadline))
    with client.stream(
        "GET",
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept-Encoding": "identity",
        },
        params=params,
        timeout=timeout,
        follow_redirects=False,
    ) as response:
        if response.status_code != 200 or response.headers.get(
            "Content-Encoding", "identity"
        ).lower() not in {"", "identity"}:
            raise ValueError("Meta media response rejected")
        size = response.headers.get("Content-Length")
        if size is not None and (not size.isdecimal() or int(size) > limit):
            raise ValueError("Meta media size limit exceeded")
        data = bytearray()
        for chunk in response.iter_raw(chunk_size=65_536):
            _remaining(deadline)
            data.extend(chunk)
            if len(data) > limit:
                raise ValueError("Meta media size limit exceeded")
        _remaining(deadline)
        return bytes(data)


def _media_url(value: object) -> str:
    if (
        not isinstance(value, str)
        or len(value) > 4096
        or any(not 33 <= ord(c) <= 126 for c in value)
        or "\\" in value
    ):
        raise ValueError("Invalid Meta media URL")
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or url.netloc not in {"lookaside.fbsbx.com", "lookaside.fbsbx.com:443"}
        or url.path != "/whatsapp_business/attachments/"
        or not url.query
        or url.fragment
    ):
        raise ValueError("Unapproved Meta media URL")
    return value


def _digest(value: object) -> bytes:
    if not isinstance(value, str):
        raise ValueError("Invalid Meta media digest")
    if re.fullmatch(r"[0-9a-fA-F]{64}", value):
        return bytes.fromhex(value)
    decoded = base64.b64decode(value, validate=True)
    if len(decoded) != 32:
        raise ValueError("Invalid Meta media digest")
    return decoded


def download_audio(
    client: httpx.Client,
    media_id: str,
    phone_id: str,
    version: str,
    token: str,
    deadline: float,
) -> bytes:
    if (
        not re.fullmatch(r"[0-9]{1,32}", media_id)
        or not re.fullmatch(r"[0-9]{1,32}", phone_id)
        or not re.fullmatch(r"v[0-9]{1,3}\.[0-9]{1,2}", version)
    ):
        raise ValueError("Invalid Meta media identifiers")
    metadata = json.loads(
        _read(
            client,
            f"https://graph.facebook.com/{version}/{media_id}",
            token,
            deadline,
            65_536,
            {"phone_number_id": phone_id},
        )
    )
    if (
        not isinstance(metadata, dict)
        or metadata.get("id") != media_id
        or not isinstance(metadata.get("mime_type"), str)
        or metadata["mime_type"].split(";", 1)[0].strip().lower() != "audio/ogg"
    ):
        raise ValueError("Only WhatsApp Ogg/Opus audio is supported")
    size = metadata.get("file_size")
    if isinstance(size, str) and size.isascii() and size.isdecimal():
        size = int(size)
    if type(size) is not int or not 0 < size <= MAX_AUDIO_BYTES:
        raise ValueError("Meta audio size limit exceeded")
    expected = _digest(metadata.get("sha256"))
    data = _read(
        client, _media_url(metadata.get("url")), token, deadline, MAX_AUDIO_BYTES
    )
    if (
        len(data) != size
        or not data.startswith(b"OggS")
        or not hmac.compare_digest(hashlib.sha256(data).digest(), expected)
    ):
        raise ValueError("Meta audio integrity check failed")
    return data


def transcribe_local(settings: "Settings", data: bytes, deadline: float) -> str:
    # Do not inherit application credentials, proxy settings or model-hub tokens.
    env = {
        key: os.environ[key]
        for key in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "TMPDIR")
        if key in os.environ
    }
    env.update(
        {
            "HF_HUB_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "CUDA_VISIBLE_DEVICES": "",
            "OMP_NUM_THREADS": "4",
        }
    )
    result = subprocess.run(
        [
            settings.audio_python,
            "-I",
            str(Path(__file__).with_name("audio_worker.py").resolve()),
            settings.audio_model_dir,
            settings.audio_language,
            settings.audio_engine,
            "--profile",
            settings.audio_preprocess,
        ],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        timeout=_remaining(deadline),
        check=False,
    )
    if result.returncode or len(result.stdout) > 1_200_010:
        raise ValueError("Local audio transcription failed")
    text = json.loads(result.stdout)
    if not isinstance(text, str) or not text.strip() or len(text) > 100_000:
        raise ValueError("Local audio transcription is empty or invalid")
    text.encode("utf-8")
    return text.strip()


def transcribe_whatsapp(
    settings: "Settings", media_id: str, phone_id: str, deadline: float
) -> str:
    # Separate from the AI provider client: never reuse its credentials or proxies.
    with httpx.Client(trust_env=False, follow_redirects=False) as client:
        data = download_audio(
            client,
            media_id,
            phone_id,
            settings.meta_graph_version,
            settings.meta_media_token,
            deadline,
        )
    return transcribe_local(settings, data, deadline)
