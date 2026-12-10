"""Offline tests for the optional tenant-owned Copilot gateway contract."""

import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from app.excel import read_catalog, read_mapping
from app.pipeline import run_pipeline
from app.providers import StructuredRequest, make_provider
from app.settings import Settings
from app.store import Store
from app.worker import process_one
from scripts.demo import create_examples


class Contact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str


def settings() -> Settings:
    return Settings(
        ai_provider="copilot_studio_gateway",
        ai_base_url="https://gateway.example.invalid/v1",
        ai_api_key="a" * 32,
        model="copilot-studio",
        ai_daily_call_limit=2,
        ai_monthly_call_limit=10,
    )


def request() -> StructuredRequest:
    return StructuredRequest(
        "Extract contact email.", {"message": "compras@example.com"}, Contact, "contact"
    )


def test_gateway_uses_existing_privacy_boundary() -> None:
    config = settings()
    config.validate_provider()

    def mock(req: httpx.Request) -> httpx.Response:
        assert str(req.url) == "https://gateway.example.invalid/v1/extract"
        assert req.headers["authorization"] == "Bearer " + "a" * 32
        assert req.headers["accept-encoding"] == "identity"
        body = json.loads(req.content)
        assert set(body) == {"instructions", "data", "schema", "name"}
        assert "compras@example.com" not in req.content.decode()
        assert body["name"] == "contact"
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": {"email": body["data"]["message"]},
                "usage": None,
            },
        )

    with httpx.Client(transport=httpx.MockTransport(mock)) as client:
        value, usage = run_pipeline(
            make_provider(client, config),
            config.model,
            request(),
            lambda result, masking: masking.restore_identifier(result.email, "EMAIL"),
        )
    assert value == "compras@example.com"
    assert usage == {}


@pytest.mark.parametrize(
    "changes",
    [
        {"ai_base_url": "http://gateway.example.invalid/v1"},
        {"ai_base_url": "https://user:pass@gateway.example.invalid/v1"},
        {"ai_base_url": "https://gateway.example.invalid/v1?"},
        {"ai_base_url": "https://gateway.example.invalid/v1#"},
        {"ai_base_url": "https://gateway.example.invalid/other"},
        {"ai_api_key": "short"},
        {"ai_api_key": "a" * 31 + "\n"},
        {"api_key": "a" * 32},
        {"audio_api_key": "a" * 32},
        {"model": "another-agent"},
        {"fallback": "other"},
        {"auto_accept": True},
        {"ai_daily_call_limit": 0},
        {"ai_monthly_call_limit": 0},
        {"ai_daily_token_limit": 100},
        {"ai_monthly_token_limit": 100},
    ],
)
def test_gateway_requires_explicit_safe_configuration(changes: dict) -> None:
    with pytest.raises(ValueError):
        replace(settings(), **changes).validate_provider()


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"status": "incomplete", "output": {}, "usage": None},
        {"status": "completed", "output": "not an object", "usage": None},
        {"status": "completed", "output": {}, "usage": None},
        {
            "status": "completed",
            "output": {"email": "x", "extra": 1},
            "usage": None,
        },
        {
            "status": "completed",
            "output": {"email": "x"},
            "usage": {"input_tokens": True, "output_tokens": 0},
        },
        {
            "status": "completed",
            "output": {"email": "x"},
            "usage": {"input_tokens": -1, "output_tokens": 0},
        },
        {
            "status": "completed",
            "output": {"email": "x"},
            "usage": {"input_tokens": 1},
        },
    ],
)
def test_gateway_rejects_invalid_envelopes(payload: object) -> None:
    def mock(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    config = settings()
    with httpx.Client(transport=httpx.MockTransport(mock)) as client:
        with pytest.raises(ValueError):
            make_provider(client, config).generate(config.model, request())


@pytest.mark.parametrize(
    ("status", "headers", "body"),
    [
        (302, {"location": "https://other.invalid"}, b""),
        (401, {"content-type": "application/json"}, b"{}"),
        (200, {"content-type": "text/html"}, b"<html>"),
        (200, {"content-type": "application/json"}, b"not-json"),
        (200, {"content-type": "application/json"}, b"x" * (256 * 1024 + 1)),
    ],
    ids=["redirect", "unauthorized", "html", "malformed", "oversized"],
)
def test_gateway_transport_rejects_without_redirect(
    status: int, headers: dict[str, str], body: bytes
) -> None:
    calls = []

    def mock(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url))
        return httpx.Response(status, headers=headers, content=body)

    config = settings()
    with httpx.Client(
        transport=httpx.MockTransport(mock), follow_redirects=True
    ) as client:
        with pytest.raises((ValueError, httpx.HTTPStatusError)):
            make_provider(client, config).generate(config.model, request())
    assert calls == ["https://gateway.example.invalid/v1/extract"]


@pytest.mark.parametrize("exhausted", [False, True])
def test_gateway_worker_reserves_and_requires_review(
    tmp_path: Path, exhausted: bool
) -> None:
    create_examples(tmp_path)
    config = replace(
        settings(),
        data=tmp_path,
        demo=False,
        auto_accept=True,
        ai_daily_call_limit=1,
        debounce=0,
        max_wait=0,
    )
    store = Store(tmp_path / "orders.sqlite3")
    catalog = read_catalog(tmp_path / "catalog.xlsx", read_mapping(config.config))
    store.ingest([("m1", "sender", "Gracias", 100)])
    if exhausted:
        assert store.reserve_inference(1, 10, 0, 0)
    calls = []

    def mock(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url))
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": {
                    "intent": "non_order",
                    "operations": [],
                    "delivery_date": None,
                    "ambiguities": [],
                    "evidence": "Gracias",
                },
                "usage": {"input_tokens": 2, "output_tokens": 1},
            },
        )

    # Even a direct worker invocation bypassing startup validation cannot
    # auto-ignore or apply a Copilot result.
    with httpx.Client(transport=httpx.MockTransport(mock)) as client:
        assert process_one(store, config, catalog, client)
    job = store.list_rows("SELECT state,issues FROM jobs")[0]
    assert job["state"] == ("queued" if exhausted else "review")
    assert len(calls) == (0 if exhausted else 1)
    assert store.list_rows("SELECT calls FROM inference_calls")[0]["calls"] == 1
    assert store.list_rows("SELECT id FROM orders") == []
    if not exhausted:
        assert "Copilot Studio" in job["issues"]
        assert store.list_rows("SELECT input_tokens,output_tokens FROM usage") == [
            {"input_tokens": 2, "output_tokens": 1}
        ]
