"""Opt-in connected workspace identity, bound to its sources and AI recipient."""

import hashlib
import hmac
import json
import re
import sqlite3
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.settings import Settings

SCOPE_SCHEMA = """
CREATE TABLE IF NOT EXISTS processing_scope (
    id INTEGER PRIMARY KEY CHECK(id=1),
    scope TEXT NOT NULL
);
"""


def scope_id(settings: "Settings") -> str:
    """Derive an opaque workspace ID without storing keys or source IDs in paths."""
    if settings.ai_provider not in {"llama_cpp", "openai"}:
        raise ValueError("Unsupported connected pilot provider.")
    # Use the private per-user CSRF secret as the salt, not a credential
    # shared with an ingestion adapter. Domain-separate from CSRF tokens.
    # Use a slow KDF because the binding can include low-entropy secrets.
    remote = settings.ai_provider == "openai"
    endpoint = settings.api_base if remote else settings.ai_base_url
    credential = settings.api_key if remote else settings.ai_api_key
    binding = json.dumps(
        {
            "version": 2,
            "provider": settings.ai_provider,
            "endpoint": endpoint,
            "model": settings.model,
            "fallback": settings.fallback,
            "credential": credential,
            "whatsapp_sources": settings.whatsapp_sources,
            "meta_secret": settings.meta_secret,
            "meta_verify": settings.meta_verify,
            "json_sources": settings.json_sources,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        binding,
        b"MEP-connected-scope-v2\x00" + settings.csrf_secret.encode(),
        600_000,
    ).hex()
    prefix = "openai" if remote else "local"
    return f"{prefix}-{digest}"


def validate_scope_value(scope: str) -> None:
    if scope and not re.fullmatch(r"(?:local|openai)-[0-9a-f]{64}", scope):
        raise ValueError("Invalid connected workspace identity.")


def validate_scoped_settings(settings: "Settings") -> None:
    if not settings.data_scope:
        return
    validate_scope_value(settings.data_scope)
    if (
        settings.demo
        or not settings.desktop_managed
        or settings.module != "orders"
        or settings.ai_profile_file is not None
        or settings.auto_accept
        or settings.meta_phone_id
        or settings.whatsapp_audio_sources != "[]"
        or settings.audio_allow_cloud
        or settings.fallback
        or len(settings.csrf_secret) < 32
    ):
        raise ValueError("Unsupported connected pilot configuration.")
    if settings.ai_provider == "openai" and not (
        settings.ai_daily_call_limit > 0 and settings.ai_monthly_call_limit > 0
    ):
        raise ValueError("Connected cloud pilot requires positive call limits.")
    settings.validate_provider(require_key=True)
    if not hmac.compare_digest(settings.data_scope, scope_id(settings)):
        raise ValueError("Connected workspace configuration changed.")


def check_database_scope(
    db: sqlite3.Connection, scope: str, *, initialize: bool = False
) -> None:
    """Only a genuinely empty database can acquire a new connected scope."""
    validate_scope_value(scope)
    present = db.execute(
        "SELECT 1 FROM sqlite_schema WHERE name='processing_scope'"
    ).fetchone()
    if present:
        rows = db.execute("SELECT id,scope FROM processing_scope").fetchall()
        if (
            not scope
            or db.execute("PRAGMA application_id").fetchone()[0] == 0
            or len(rows) != 1
            or rows[0][0] != 1
            or not isinstance(rows[0][1], str)
            or not hmac.compare_digest(rows[0][1], scope)
        ):
            raise ValueError("Database belongs to a different connected workspace.")
    elif scope:
        empty = not db.execute(
            "SELECT 1 FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' LIMIT 1"
        ).fetchone()
        if (
            not initialize
            or not empty
            or db.execute("PRAGMA application_id").fetchone()[0]
        ):
            raise ValueError(
                "Existing database cannot be assigned a connected workspace."
            )
        db.execute(SCOPE_SCHEMA)
        db.execute("INSERT INTO processing_scope VALUES(1,?)", (scope,))
