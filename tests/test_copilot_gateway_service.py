"""Gateway service tests with an injected, non-network upstream."""

import json

import pytest
from fastapi.testclient import TestClient

from app.domain import Extraction
from integrations.copilot_gateway import connection_host, create_gateway

SECRET = "s" * 32
HEADERS = {"Authorization": "Bearer " + SECRET}
OUTPUT = {
    "intent": "non_order",
    "operations": [],
    "delivery_date": None,
    "ambiguities": [],
    "evidence": "Gracias",
}


def body() -> dict:
    return {
        "instructions": "Extract the order.",
        "data": {"messages": [{"text": "Gracias"}]},
        "name": "order_extraction",
        "schema": Extraction.model_json_schema(),
    }


def test_gateway_service_authentication_and_output() -> None:
    calls: list[str] = []

    async def invoke(prompt: str) -> str:
        calls.append(prompt)
        return json.dumps(OUTPUT)

    with TestClient(create_gateway(SECRET, invoke)) as client:
        assert client.post("/v1/extract", json=body()).status_code == 401
        assert not calls
        response = client.post("/v1/extract", headers=HEADERS, json=body())
    assert response.status_code == 200
    assert response.json() == {"status": "completed", "output": OUTPUT, "usage": None}
    assert len(calls) == 1 and "Gracias" in calls[0]


@pytest.mark.parametrize(
    "change",
    [{"name": "other"}, {"schema": {}}, {"data": []}, {"extra": True}],
)
def test_gateway_service_rejects_unexpected_task(change: dict) -> None:
    async def invoke(prompt: str) -> str:
        pytest.fail("Invalid task must not be sent upstream")

    with TestClient(create_gateway(SECRET, invoke)) as client:
        result = client.post("/v1/extract", headers=HEADERS, json=body() | change)
    assert result.status_code == 400


@pytest.mark.parametrize(
    "reply",
    [
        "not-json",
        json.dumps(OUTPUT) + json.dumps(OUTPUT),
        json.dumps(OUTPUT | {"extra": 1}),
        json.dumps(OUTPUT).replace('"intent":', '"intent":"new","intent":'),
        "x" * (128 * 1024 + 1),
    ],
    ids=["prose", "multiple", "schema", "duplicate", "oversized"],
)
def test_gateway_service_rejects_invalid_reply(reply: str) -> None:
    async def invoke(prompt: str) -> str:
        return reply

    with TestClient(create_gateway(SECRET, invoke)) as client:
        result = client.post("/v1/extract", headers=HEADERS, json=body())
    assert result.status_code == 502
    assert result.json() == {"error": "upstream_failed"}


def test_gateway_service_bounds_input() -> None:
    async def invoke(prompt: str) -> str:
        pytest.fail("Oversized input must not reach agent")

    with TestClient(create_gateway(SECRET, invoke)) as client:
        result = client.post(
            "/v1/extract",
            headers=HEADERS,
            json=body() | {"data": {"text": "x" * (1024 * 1024 + 1)}},
        )
    assert result.status_code == 413


@pytest.mark.parametrize(
    "url",
    [
        "http://api.powerplatform.com/copilotstudio/bots/x",
        "https://api.powerplatform.com.evil.invalid/copilotstudio/bots/x",
        "https://user@api.powerplatform.com/copilotstudio/bots/x",
        "https://api.powerplatform.com:8443/copilotstudio/bots/x",
        "https://api.powerplatform.com/other",
        "https://api.powerplatform.com/copilotstudio/../other",
    ],
)
def test_sdk_endpoint_restriction(url: str) -> None:
    with pytest.raises(ValueError):
        connection_host(url)


def test_sdk_endpoint_public_cloud() -> None:
    assert (
        connection_host(
            "https://abc.de.environment.api.powerplatform.com/copilotstudio/bots/x"
        )
        == "abc.de.environment.api.powerplatform.com"
    )
