"""Bounded benchmark control-flow and request limits without inference."""

import json
from pathlib import Path

import httpx
import pytest

from app.settings import Settings
from benchmarks.orders import bounded_direct
from benchmarks.orders.run_cloud import BODY_LIMIT, CALL_LIMIT, RequestGuard


@pytest.mark.parametrize(
    ("errors", "expected_count", "expected_status"),
    [
        ([False, True, True, False], 3, "stopped: consecutive errors"),
        ([True, False, True, False], 4, "complete"),
        ([False, False, True, True], 4, "complete"),
    ],
)
def test_consecutive_error_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    errors: list[bool], expected_count: int, expected_status: str,
) -> None:
    calls = []

    def fake(case: dict, *args: object, **kwargs: object) -> dict:
        calls.append(case["id"])
        return {"error": case["error"], "id": case["id"]}

    monkeypatch.setattr(bounded_direct, "evaluate_case", fake)
    cases = [{"id": i, "error": error} for i, error in enumerate(errors)]
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(500))) as client:
        rows, status = bounded_direct.run_cases(cases, client, Settings(), None, tmp_path)
    assert len(rows) == len(calls) == expected_count
    assert status == expected_status
    saved = [json.loads(line) for line in (tmp_path / "cases.jsonl").read_text().splitlines()]
    assert saved == rows


def request(**changes: object) -> httpx.Request:
    body = {
        "model": "gpt-6-luna",
        "store": False,
        "instructions": "synthetic",
        "input": "{}",
        "max_output_tokens": 2000,
        "text": {"format": {"strict": True}},
        **changes,
    }
    return httpx.Request("POST", "https://api.openai.com/v1/responses", json=body)


def test_cloud_call_limit() -> None:
    guard = RequestGuard("https://api.openai.com/v1")
    for _ in range(CALL_LIMIT):
        guard.check(request())
    with pytest.raises(ValueError):
        guard.check(request())
    assert guard.calls == CALL_LIMIT


@pytest.mark.parametrize(
    "changes",
    [
        {"model": "another-model"},
        {"store": True},
        {"max_output_tokens": 2001},
        {"input": "x" * BODY_LIMIT},
        {"tools": []},
    ],
)
def test_cloud_request_rejected(changes: dict) -> None:
    guard = RequestGuard("https://api.openai.com/v1")
    with pytest.raises(ValueError):
        guard.check(request(**changes))
    assert guard.calls == 0
