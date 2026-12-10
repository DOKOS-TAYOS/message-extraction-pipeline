"""Provider-neutral structured inference contract and OpenAI implementation."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from app.settings import Settings
import json

import httpx
from pydantic import BaseModel


@dataclass(frozen=True)
class StructuredRequest:
    instructions: str
    data: dict
    schema: type[BaseModel]
    name: str


class Provider(Protocol):
    def generate(
        self, model: str, request: StructuredRequest
    ) -> tuple[BaseModel, dict]: ...


@dataclass
class OpenAIProvider:
    client: httpx.Client
    base_url: str
    api_key: str = field(repr=False)
    max_output_tokens: int

    def generate(
        self, model: str, request: StructuredRequest
    ) -> tuple[BaseModel, dict]:
        response = self.client.post(
            f"{self.base_url}/responses",
            headers={"Authorization": f"Bearer {self.api_key}"},
            follow_redirects=False,
            json={
                "model": model,
                "store": False,
                "instructions": request.instructions,
                "input": json.dumps(request.data, ensure_ascii=False),
                "max_output_tokens": self.max_output_tokens,
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": request.name,
                        "strict": True,
                        "schema": request.schema.model_json_schema(),
                    }
                },
            },
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("status") != "completed":
            raise ValueError("Incomplete model response")
        text = "".join(
            c.get("text", "")
            for item in payload.get("output", [])
            if item.get("type") == "message"
            for c in item.get("content", [])
            if c.get("type") == "output_text"
        )
        return request.schema.model_validate_json(text), payload.get("usage") or {}


@dataclass
class ChatCompletionsProvider:
    """Adapter for endpoints explicitly supporting strict JSON Schema outputs."""

    client: httpx.Client
    base_url: str
    api_key: str = field(repr=False)
    max_output_tokens: int
    azure_key: bool = False

    def generate(
        self, model: str, request: StructuredRequest
    ) -> tuple[BaseModel, dict]:
        response = self.client.post(
            f"{self.base_url}/chat/completions",
            headers=(
                {"api-key": self.api_key}
                if self.azure_key
                else {"Authorization": f"Bearer {self.api_key}"}
            ),
            follow_redirects=False,
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": request.instructions},
                    {
                        "role": "user",
                        "content": json.dumps(request.data, ensure_ascii=False),
                    },
                ],
                "max_completion_tokens": self.max_output_tokens,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": request.name,
                        "strict": True,
                        "schema": request.schema.model_json_schema(),
                    },
                },
            },
        )
        response.raise_for_status()
        payload = response.json()
        choice = payload["choices"][0]
        if choice.get("finish_reason") != "stop" or choice["message"].get("refusal"):
            raise ValueError("Incomplete or refused model response")
        usage = payload.get("usage") or {}
        return request.schema.model_validate_json(choice["message"]["content"]), {
            "input_tokens": usage.get("prompt_tokens", 0),
            "output_tokens": usage.get("completion_tokens", 0),
        }


@dataclass
class AnthropicProvider:
    """Anthropic Messages API with structured outputs; no SDK required."""

    client: httpx.Client
    api_key: str = field(repr=False)
    max_output_tokens: int

    def generate(
        self, model: str, request: StructuredRequest
    ) -> tuple[BaseModel, dict]:
        response = self.client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
            },
            follow_redirects=False,
            json={
                "model": model,
                "system": request.instructions,
                "messages": [
                    {
                        "role": "user",
                        "content": json.dumps(request.data, ensure_ascii=False),
                    }
                ],
                "max_tokens": self.max_output_tokens,
                "output_config": {
                    "format": {
                        "type": "json_schema",
                        "schema": request.schema.model_json_schema(),
                    }
                },
            },
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("stop_reason") != "end_turn":
            raise ValueError("Incomplete or refused model response")
        text = "".join(
            block["text"] for block in payload["content"] if block.get("type") == "text"
        )
        usage = payload.get("usage") or {}
        return request.schema.model_validate_json(text), {
            "input_tokens": (
                usage.get("input_tokens", 0)
                + usage.get("cache_creation_input_tokens", 0)
                + usage.get("cache_read_input_tokens", 0)
            ),
            "output_tokens": usage.get("output_tokens", 0),
        }


@dataclass
class LlamaCppProvider:
    """Local llama-server using its chat template and schema-constrained output."""

    client: httpx.Client
    base_url: str
    api_key: str = field(repr=False)
    max_output_tokens: int

    def generate(
        self, model: str, request: StructuredRequest
    ) -> tuple[BaseModel, dict]:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        response = self.client.post(
            f"{self.base_url}/chat/completions",
            headers=headers,
            follow_redirects=False,
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": request.instructions},
                    {
                        "role": "user",
                        "content": json.dumps(request.data, ensure_ascii=False),
                    },
                ],
                "max_tokens": self.max_output_tokens,
                "stream": False,
                "response_format": {
                    "type": "json_schema",
                    "schema": request.schema.model_json_schema(),
                },
            },
        )
        response.raise_for_status()
        payload = response.json()
        choice = payload["choices"][0]
        if choice.get("finish_reason") != "stop" or choice["message"].get("refusal"):
            raise ValueError("Incomplete or refused model response")
        usage = payload.get("usage") or {}
        return request.schema.model_validate_json(choice["message"]["content"]), {
            "input_tokens": usage.get("prompt_tokens", 0),
            "output_tokens": usage.get("completion_tokens", 0),
        }


def make_provider(client: httpx.Client, settings: "Settings") -> Provider:
    if settings.ai_provider == "anthropic":
        return AnthropicProvider(
            client, settings.ai_api_key, settings.max_output_tokens
        )
    if settings.ai_provider == "llama_cpp":
        return LlamaCppProvider(
            client,
            settings.ai_base_url.rstrip("/"),
            settings.ai_api_key,
            settings.max_output_tokens,
        )
    if settings.ai_provider in {"chat_completions", "azure_openai"}:
        return ChatCompletionsProvider(
            client,
            settings.ai_base_url.rstrip("/"),
            settings.ai_api_key,
            settings.max_output_tokens,
            azure_key=settings.ai_provider == "azure_openai",
        )
    if settings.ai_provider == "openai":
        return OpenAIProvider(
            client, settings.api_base, settings.api_key, settings.max_output_tokens
        )
    raise ValueError("Unknown AI provider")
