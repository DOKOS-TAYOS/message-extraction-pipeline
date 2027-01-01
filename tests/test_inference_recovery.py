"""Offline regression tests for durable inference recovery and its safe status."""

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.excel import read_catalog, read_mapping
from app.main import create_app
from app.observability import Telemetry
from app.recovery import InferenceFailure, classify_failure, retry_delay
from app.settings import Settings
from app.store import Store
from app.worker import process_one
from scripts.demo import create_examples


@pytest.fixture
def config(tmp_path: Path) -> Settings:
    create_examples(tmp_path)
    return Settings(
        data=tmp_path,
        admin_password="test-password-not-for-production",
        csrf_secret="c" * 32,
        debounce=0,
        max_wait=0,
        output_format="json",
    )


@pytest.mark.parametrize(
    "status,body,provider,category,code",
    [
        (
            429,
            {"error": {"code": "credit_balance_exhausted"}},
            "openai",
            "billing",
            "credit_balance_exhausted",
        ),
        (
            429,
            {"error": {"type": "insufficient_quota"}},
            "openai",
            "billing",
            "insufficient_quota",
        ),
        (
            429,
            {"error": {"code": "project_spend_limit_exceeded"}},
            "openai",
            "billing",
            "project_spend_limit_exceeded",
        ),
        (
            429,
            {"error": {"code": "rate_limit_exceeded"}},
            "openai",
            "rate_limit",
            "rate_limit_exceeded",
        ),
        (
            429,
            {"error": {"code": "private-unknown-code"}},
            "openai",
            "rate_limit_or_quota",
            "http_429",
        ),
        (
            402,
            {"error": {"type": "billing_error"}},
            "anthropic",
            "billing",
            "billing_error",
        ),
        (
            429,
            {
                "error": {
                    "type": "rate_limit_error",
                    "details": {"error_code": "enforced_spend_limit_reached"},
                }
            },
            "anthropic",
            "billing",
            "enforced_spend_limit_reached",
        ),
        (
            429,
            {"error": {"type": "rate_limit_error"}},
            "anthropic",
            "rate_limit_or_quota",
            "http_429",
        ),
        (
            400,
            {
                "error": {
                    "message": "Your credit balance is too low to access the Anthropic API."
                }
            },
            "anthropic",
            "billing",
            "credit_balance_exhausted",
        ),
        (401, {}, "openai", "authentication", "http_401"),
        (403, {}, "openai", "authentication", "http_403"),
        (404, {}, "llama_cpp", "configuration", "http_404"),
        (
            503,
            {"error": {"code": "server_is_overloaded"}},
            "openai",
            "unavailable",
            "server_is_overloaded",
        ),
        (529, {}, "anthropic", "unavailable", "http_529"),
    ],
)
def test_classification(
    status: int, body: dict, provider: str, category: str, code: str
) -> None:
    response = httpx.Response(
        status,
        json=body,
        headers={"Retry-After": "120"},
        request=httpx.Request("POST", "https://example.invalid"),
    )
    with pytest.raises(httpx.HTTPStatusError) as error:
        response.raise_for_status()
    assert classify_failure(error.value, provider) == InferenceFailure(
        category, code, 120
    )


def test_request_specific_and_malformed_errors() -> None:
    request = httpx.Request("POST", "https://example.invalid")
    for status in (400, 422, 413):
        response = httpx.Response(status, content=b"not json", request=request)
        with pytest.raises(httpx.HTTPStatusError) as error:
            response.raise_for_status()
        assert classify_failure(error.value, "openai") is None
    assert classify_failure(ValueError("private"), "openai") is None
    assert classify_failure(httpx.ReadTimeout("private"), "openai") == InferenceFailure(
        "unavailable", "timeout"
    )
    assert classify_failure(
        httpx.ConnectError("private"), "openai"
    ) == InferenceFailure("unavailable", "network")
    response = httpx.Response(429, content=b"private", request=request)
    with pytest.raises(httpx.HTTPStatusError) as error:
        response.raise_for_status()
    assert classify_failure(error.value, "openai") == InferenceFailure(
        "rate_limit_or_quota", "http_429"
    )


def test_backoff_and_retry_after() -> None:
    failure = InferenceFailure("unavailable", "http_503")
    assert retry_delay(failure, 1, 30, 900, 900) == 30
    assert retry_delay(failure, 2, 30, 900, 900) == 60
    assert retry_delay(failure, 100, 30, 900, 900) == 900
    billing = InferenceFailure("billing", "insufficient_quota")
    assert retry_delay(billing, 1, 30, 900, 900) == 900
    budget = InferenceFailure("budget", "inference_budget_exhausted")
    assert retry_delay(budget, 1, 30, 900, 900) == 60
    rate = InferenceFailure("rate_limit", "slow_down", 1200)
    assert retry_delay(rate, 1, 30, 900, 900) == 1200
    date = format_datetime(
        datetime.now(timezone.utc) + timedelta(seconds=1800), usegmt=True
    )
    response = httpx.Response(
        429,
        headers={"Retry-After": date},
        request=httpx.Request("POST", "https://example.invalid"),
    )
    with pytest.raises(httpx.HTTPStatusError) as error:
        response.raise_for_status()
    failure = classify_failure(error.value, "openai")
    assert failure is not None
    assert 1790 < failure.retry_after <= 1800


def _success() -> httpx.Response:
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
        "evidence": "2 kg de patata",
    }
    return httpx.Response(
        200,
        json={
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": json.dumps(result)}],
                }
            ],
            "usage": {"input_tokens": 10, "output_tokens": 20},
        },
    )


def _due(store: Store) -> None:
    with store.tx(True) as db:
        db.execute("UPDATE inference_pause SET next_retry_at=0")


def test_outage_survives_restart_and_resumes_queue(config: Settings) -> None:
    settings = replace(config, demo=False, api_key="mock", max_attempts=1)
    path = settings.data / "orders.sqlite3"
    store = Store(path)
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    store.ingest([("first", "customer", "2 kg de patata", 100)])
    telemetry = Telemetry()
    calls = []

    def generate(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) <= 5:
            return httpx.Response(
                429,
                json={
                    "error": {
                        "code": "credit_balance_exhausted",
                        "message": "private-provider-body",
                    }
                },
            )
        return _success()

    with httpx.Client(transport=httpx.MockTransport(generate)) as client:
        for attempt in range(1, 6):
            assert process_one(store, settings, catalog, client, telemetry=telemetry)
            pause = store.operational_counts()["inference_pause"]
            assert pause["category"] == "billing"
            assert pause["code"] == "credit_balance_exhausted"
            assert pause["failures"] == attempt
            assert pause["next_retry_at"] - pause["last_failure_at"] == 900
            job = store.list_rows("SELECT * FROM jobs")[0]
            assert job["state"] == "queued"
            assert job["attempts"] == job["retry_baseline"] == attempt
            if attempt == 1:
                store.ingest([("later", "customer", "3 kg de patata", 101)])
                store.ingest([("other", "other-customer", "2 kg de patata", 102)])
            store = Store(path)
            store.recover()
            pause = store.operational_counts()["inference_pause"]
            assert pause["waiting_messages"] == 3
            assert not process_one(store, settings, catalog, client)
            assert len(calls) == attempt
            assert store.list_rows("SELECT id FROM jobs") == [{"id": job["id"]}]
            _due(store)

        assert process_one(store, settings, catalog, client, telemetry=telemetry)
        assert store.operational_counts()["inference_pause"] is None
        assert store.list_rows("SELECT state FROM jobs") == [{"state": "review"}]
        assert store.list_rows("SELECT job_id FROM messages WHERE id='later'") == [
            {"job_id": None}
        ]
        assert process_one(store, settings, catalog, client, telemetry=telemetry)
        assert len(calls) == 7
    snapshot = telemetry.snapshot()
    assert snapshot["events"]["inference_resumed"] == 1
    assert "private-provider-body" not in json.dumps(snapshot)
    assert len(store.list_rows("SELECT id FROM messages")) == 3


def test_local_budget_resumes_without_paid_probe(config: Settings) -> None:
    settings = replace(config, demo=False, api_key="mock", ai_daily_call_limit=1)
    store = Store(settings.data / "orders.sqlite3")
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    store.ingest([("msg", "customer", "2 kg de patata", 100)])
    assert store.reserve_inference(1, 0, 0, 0)
    calls = []

    def generate(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return _success()

    with httpx.Client(transport=httpx.MockTransport(generate)) as client:
        assert process_one(store, settings, catalog, client)
        assert not process_one(store, settings, catalog, client)
        assert not calls
        pause = store.operational_counts()["inference_pause"]
        assert pause["category"] == "budget"
        assert pause["next_retry_at"] - pause["last_failure_at"] == 60
        initial_job = store.list_rows("SELECT * FROM jobs")[0]
        for _ in range(3):
            _due(store)
            assert not process_one(store, settings, catalog, client)
            assert not calls
            assert store.list_rows("SELECT * FROM jobs") == [initial_job]
            later_pause = store.operational_counts()["inference_pause"]
            assert later_pause["last_failure_at"] == pause["last_failure_at"]
            assert later_pause["failures"] == pause["failures"]
            assert later_pause["next_retry_at"] > later_pause["last_failure_at"]
        with store.tx(True) as db:
            db.execute("UPDATE inference_calls SET day='1970-01-01'")
        _due(store)
        assert process_one(store, settings, catalog, client)
    assert len(calls) == 1
    assert store.operational_counts()["inference_pause"] is None
    assert store.list_rows("SELECT state FROM jobs") == [{"state": "review"}]


def test_provider_failure_preserved_while_budget_blocks_retry(config: Settings) -> None:
    settings = replace(config, demo=False, api_key="mock", ai_daily_call_limit=1)
    store = Store(settings.data / "orders.sqlite3")
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    store.ingest([("msg", "customer", "2 kg de patata", 100)])
    calls = []

    def generate(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(503) if len(calls) == 1 else _success()

    with httpx.Client(transport=httpx.MockTransport(generate)) as client:
        assert process_one(store, settings, catalog, client)
        original = store.operational_counts()["inference_pause"]
        assert original["category"] == "unavailable"
        job = store.list_rows("SELECT * FROM jobs")[0]
        store = Store(settings.data / "orders.sqlite3")
        store.recover()
        for _ in range(3):
            _due(store)
            assert not process_one(store, settings, catalog, client)
            pause = store.operational_counts()["inference_pause"]
            for field in ("category", "code", "since", "last_failure_at", "failures"):
                assert pause[field] == original[field]
            assert store.list_rows("SELECT * FROM jobs") == [job]
            assert len(calls) == 1
        _due(store)
        assert process_one(
            store, replace(settings, ai_daily_call_limit=2), catalog, client
        )
    assert len(calls) == 2
    assert store.operational_counts()["inference_pause"] is None
    assert store.list_rows("SELECT state,attempts FROM jobs") == [
        {"state": "review", "attempts": 2}
    ]


@pytest.mark.parametrize("manual_settings", [{"demo": True}, {"max_chars": 1}])
def test_deferred_text_can_still_go_to_manual_review(
    config: Settings, manual_settings: dict
) -> None:
    settings = replace(config, demo=False, api_key="mock", ai_daily_call_limit=1)
    store = Store(settings.data / "orders.sqlite3")
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    store.ingest([("msg", "customer", "2 kg de patata", 100)])
    assert store.reserve_inference(1, 0, 0, 0)
    calls = []

    def generate(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return _success()

    with httpx.Client(transport=httpx.MockTransport(generate)) as client:
        assert process_one(store, settings, catalog, client)
        _due(store)
        assert process_one(store, replace(settings, **manual_settings), catalog, client)
    assert not calls
    assert store.list_rows("SELECT state FROM jobs") == [{"state": "review"}]


def test_request_specific_error_does_not_suspend_queue(config: Settings) -> None:
    settings = replace(config, demo=False, api_key="mock", max_attempts=1)
    store = Store(settings.data / "orders.sqlite3")
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    store.ingest([("msg", "customer", "2 kg de patata", 100)])

    def invalid_request(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"code": "invalid_request"}})

    with httpx.Client(transport=httpx.MockTransport(invalid_request)) as client:
        assert process_one(store, settings, catalog, client)
    assert store.operational_counts()["inference_pause"] is None
    assert store.list_rows("SELECT state FROM jobs") == [{"state": "review"}]


def test_pause_visible_to_both_panels_without_error_body(config: Settings) -> None:
    settings = replace(config, site_api_token="s" * 40, site_api_allow_orders=True)
    app = create_app(settings, start_worker=False)
    store = app.state.store
    store.ingest([("msg", "customer", "private-message", 100)])
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )

    def fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={
                "error": {
                    "code": "insufficient_quota",
                    "message": "private-provider-body",
                }
            },
        )

    with httpx.Client(transport=httpx.MockTransport(fail)) as client:
        live_settings = replace(settings, demo=False, api_key="mock")
        assert process_one(store, live_settings, catalog, client)
    with TestClient(app) as client:
        auth = ("admin", settings.admin_password)
        headers = {"Authorization": "Bearer " + settings.site_api_token}
        for path in ("/status", "/flow"):
            response = client.get(path, auth=auth)
            assert response.status_code == 200
            assert "Procesamiento de IA suspendido" in response.text
            assert "private-provider-body" not in response.text
        response = client.get("/api/v1/status", headers=headers)
        pause = response.json()["queue"]["inference_pause"]
        assert pause["code"] == "insufficient_quota" and pause["waiting_messages"] == 1
        assert "private-provider-body" not in response.text
        response = client.get("/api/v1/flow", headers=headers)
        assert response.json()["inference_pause"]["code"] == "insufficient_quota"
        assert "private-provider-body" not in response.text


def test_deferral_is_atomic_with_stale_attempt_guard(tmp_path: Path) -> None:
    store = Store(tmp_path / "queue.sqlite3")
    store.ingest([("msg", "customer", "test", 100)])
    job = store.claim(0, 0, 30)
    assert job is not None
    with pytest.raises(ValueError, match="changed"):
        store.defer_inference(
            {**job, "attempts": job["attempts"] + 1},
            InferenceFailure("billing", "insufficient_quota"),
            transient_seconds=30,
            maximum_seconds=900,
            action_seconds=900,
        )
    assert store.operational_counts()["inference_pause"] is None
    assert store.list_rows("SELECT state FROM jobs") == [{"state": "processing"}]
