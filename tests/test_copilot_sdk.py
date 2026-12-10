"""Exercise the actual SDK wiring with synthetic activities; no tenant access."""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from integrations.copilot_gateway import invoke_sdk


def test_sdk_starts_a_fresh_conversation(monkeypatch: pytest.MonkeyPatch) -> None:
    sdk = pytest.importorskip("microsoft_agents.copilotstudio.client")
    counts: list[str] = []

    class Client:
        def __init__(self, config: Any, token: str) -> None:
            self.trace = config.client_session_settings["trace_configs"][0]
            assert token == "synthetic-token"
            assert not config.enable_diagnostics
            assert not config.use_experimental_endpoint
            self.url = config.direct_connect_url

        async def send(self, conversation: str) -> None:
            params = SimpleNamespace(method="POST", url=self.url)
            for callback in self.trace.on_request_start:
                await callback(None, None, params)
            params.response = SimpleNamespace(
                status=200, headers={"x-ms-conversationid": conversation}
            )
            for callback in self.trace.on_request_end:
                await callback(None, None, params)

        async def start_conversation(self, emit_start_conversation_event: bool) -> Any:
            assert not emit_start_conversation_event
            self.id = f"synthetic-{len(counts)}"
            counts.append(self.id)
            await self.send(self.id)
            if False:
                yield None

        async def ask_question(self, prompt: str, conversation_id: str) -> Any:
            assert prompt == "synthetic request"
            assert conversation_id == self.id
            await self.send(self.id)
            yield SimpleNamespace(
                type="message",
                conversation=SimpleNamespace(id=self.id),
                attachments=None,
                suggested_actions=None,
                input_hint=None,
                text='{"ok":true}',
            )
            yield SimpleNamespace(
                type="event",
                name="turn.complete",
                conversation=SimpleNamespace(id=self.id),
                attachments=None,
                suggested_actions=None,
                input_hint=None,
            )

    monkeypatch.setattr(sdk, "CopilotClient", Client)

    async def run() -> None:
        url = "https://api.powerplatform.com/copilotstudio/bots/synthetic"
        for _ in range(2):
            assert await invoke_sdk(url, "synthetic-token", "synthetic request") == (
                '{"ok":true}'
            )

    asyncio.run(run())
    assert counts == ["synthetic-0", "synthetic-1"]


@pytest.mark.parametrize("completion", ["valid", "missing", "early", "duplicate"])
def test_real_sdk_parser_requires_complete_turn(
    monkeypatch: pytest.MonkeyPatch, completion: str
) -> None:
    pytest.importorskip("microsoft_agents.copilotstudio.client")
    import aiohttp

    calls: list[str] = []
    conversation = "synthetic-conversation"
    message = {
        "type": "message",
        "conversation": {"id": conversation},
        "text": '{"ok":true}',
    }
    complete = {
        "type": "event",
        "name": "turn.complete",
        "conversation": {"id": conversation},
    }

    class Session:
        def __init__(self, **kwargs: Any) -> None:
            self.trace = kwargs["trace_configs"][0]
            assert kwargs["trust_env"] is False
            assert kwargs["auto_decompress"] is False

        async def __aenter__(self) -> "Session":
            return self

        async def __aexit__(self, *args: Any) -> None:
            pass

        @asynccontextmanager
        async def post(self, url: str, **kwargs: Any) -> Any:
            calls.append(url)
            assert kwargs["headers"]["Authorization"] == "Bearer synthetic-token"
            params = SimpleNamespace(method="POST", url=url)
            for callback in self.trace.on_request_start:
                await callback(None, None, params)
            activities = []
            if len(calls) == 2:
                activities = {
                    "valid": [message, complete],
                    "missing": [message],
                    "early": [complete, message],
                    "duplicate": [message, complete, complete],
                }[completion]

            async def lines() -> Any:
                for activity in activities:
                    yield b"event: activity\n"
                    yield b"data: " + json.dumps(activity).encode() + b"\n"
                    yield b"\n"

            response = SimpleNamespace(
                status=200,
                headers={"x-ms-conversationid": conversation},
                content=lines(),
            )
            params.response = response
            for callback in self.trace.on_request_end:
                await callback(None, None, params)
            yield response

    monkeypatch.setattr(aiohttp, "ClientSession", Session)

    async def run() -> None:
        url = (
            "https://api.powerplatform.com/copilotstudio/bots/synthetic/conversations"
        )
        if completion == "valid":
            assert await invoke_sdk(url, "synthetic-token", "synthetic request") == (
                '{"ok":true}'
            )
        else:
            with pytest.raises(ValueError, match="turn|Turn"):
                await invoke_sdk(url, "synthetic-token", "synthetic request")

    asyncio.run(run())
    assert len(calls) == 2
    assert "/conversations/" + conversation in calls[1]
