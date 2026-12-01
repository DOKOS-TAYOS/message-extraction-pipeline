"""Contract tests for the two optional providers, without external services."""

import json
from dataclasses import replace

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from app.pipeline import run_pipeline
from app.providers import StructuredRequest, make_provider
from app.settings import Settings


class Contact(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    email: str


@pytest.mark.parametrize("kind", ["anthropic", "llama_cpp"])
@pytest.mark.parametrize("incomplete", [False, True])
def test_native_provider_privacy_schema_and_usage(kind: str, incomplete: bool) -> None:
    local = kind == "llama_cpp"
    settings = Settings(
        ai_provider=kind,
        ai_base_url="http://127.0.0.1:8080/v1" if local else "",
        ai_api_key="test-key",
    )
    settings.validate_provider()

    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert "compras@example.com" not in request.content.decode()
        assert "model" in payload
        if local:
            assert str(request.url) == "http://127.0.0.1:8080/v1/chat/completions"
            assert request.headers["Authorization"] == "Bearer test-key"
            assert payload["response_format"]["schema"] == Contact.model_json_schema()
            data = json.loads(payload["messages"][1]["content"])
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "finish_reason": "length" if incomplete else "stop",
                            "message": {
                                "content": json.dumps({"email": data["email"]})
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 7, "completion_tokens": 3},
                },
            )
        assert str(request.url) == "https://api.anthropic.com/v1/messages"
        assert request.headers["x-api-key"] == "test-key"
        assert (
            payload["output_config"]["format"]["schema"] == Contact.model_json_schema()
        )
        data = json.loads(payload["messages"][0]["content"])
        return httpx.Response(
            200,
            json={
                "stop_reason": "refusal" if incomplete else "end_turn",
                "content": [
                    {"type": "text", "text": json.dumps({"email": data["email"]})}
                ],
                "usage": {
                    "input_tokens": 2,
                    "cache_read_input_tokens": 5,
                    "output_tokens": 3,
                },
            },
        )

    request = StructuredRequest(
        "Extract an email.", {"email": "compras@example.com"}, Contact, "contact"
    )
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        provider = make_provider(client, settings)

        def execute() -> tuple[str, dict]:
            return run_pipeline(
                provider,
                "test-model",
                request,
                lambda result, masking: masking.restore_identifier(
                    result.email, "EMAIL"
                ),
            )

        if incomplete:
            with pytest.raises(ValueError, match="Incomplete or refused"):
                execute()
        else:
            result, usage = execute()
            assert result == "compras@example.com"
            assert usage == {"input_tokens": 7, "output_tokens": 3}


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com:8080/v1",
        "http://127.0.0.1.evil.example:8080/v1",
        "http://user@127.0.0.1:8080/v1",
        "http://127.0.0.1:8080/v1?x=y",
        "https://127.0.0.1:8080/v1",
        "http://127.0.0.1/v1",
    ],
)
def test_llama_server_requires_explicit_loopback(url: str) -> None:
    with pytest.raises(ValueError):
        Settings(ai_provider="llama_cpp", ai_base_url=url).validate_provider()


def test_anthropic_fixed_endpoint_and_optional_local_key() -> None:
    local = Settings(ai_provider="llama_cpp", ai_base_url="http://127.0.0.1:8080/v1")
    local.validate_provider()
    anthropic = Settings(ai_provider="anthropic", ai_api_key="test-key")
    anthropic.validate_provider()
    with pytest.raises(ValueError):
        replace(anthropic, ai_api_key="").validate_provider()
    with pytest.raises(ValueError):
        replace(anthropic, ai_base_url="https://example.com/v1").validate_provider()
