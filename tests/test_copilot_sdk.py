"""Exercise the actual SDK wiring with synthetic activities; no tenant access."""

import asyncio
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

    monkeypatch.setattr(sdk, "CopilotClient", Client)

    async def run() -> None:
        url = "https://api.powerplatform.com/copilotstudio/bots/synthetic"
        for _ in range(2):
            assert await invoke_sdk(url, "synthetic-token", "synthetic request") == (
                '{"ok":true}'
            )

    asyncio.run(run())
    assert counts == ["synthetic-0", "synthetic-1"]
