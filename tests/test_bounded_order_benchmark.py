"""Bounded benchmark control-flow and request limits without inference."""

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from app.settings import Settings
from benchmarks.orders import bounded_direct, run_local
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
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    errors: list[bool],
    expected_count: int,
    expected_status: str,
) -> None:
    calls = []

    def fake(case: dict, *args: object, **kwargs: object) -> dict:
        calls.append(case["id"])
        return {"error": case["error"], "id": case["id"]}

    monkeypatch.setattr(bounded_direct, "evaluate_case", fake)
    cases = [{"id": i, "error": error} for i, error in enumerate(errors)]
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(500))
    ) as client:
        rows, status = bounded_direct.run_cases(
            cases, client, Settings(), None, tmp_path
        )
    assert len(rows) == len(calls) == expected_count
    assert status == expected_status
    saved = [
        json.loads(line) for line in (tmp_path / "cases.jsonl").read_text().splitlines()
    ]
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


def test_ambiguity_direct_uses_bounded_runner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    suite = run_local.PAIRED_SUITE
    instructions = run_local.AMBIGUITY.read_text(encoding="utf-8").strip()
    version = "1.3+" + hashlib.sha256(instructions.encode("utf-8")).hexdigest()
    fixture = run_local.ROOT / "fixtures" / f"{suite}.v2.jsonl"
    summary = {
        key: 0
        for key in (
            "errors",
            "review",
            "required_review_cases",
            "missed_required_reviews",
            "unsafe_without_review",
            "correct_with_review",
            "input_tokens",
            "output_tokens",
        )
    }
    summary.update(
        provider="llama_cpp",
        model=run_local.MODEL,
        prompt_version=version,
        dataset_sha256=run_local.sha(fixture),
        cases=39,
        exact=39,
        intent_exact=39,
        order_exact=39,
        case_latency_seconds={},
        evaluation_status="complete",
        planned_cases=39,
    )
    calls = []

    def fake_execute(
        argv: list[str],
        env: dict[str, str],
        deadline: float,
        log: Path,
    ) -> None:
        calls.append(argv[1:])
        assert env["TASK_INSTRUCTIONS_FILE"] == str(run_local.AMBIGUITY)

    monkeypatch.setattr(run_local, "execute", fake_execute)
    monkeypatch.setattr(run_local, "read_json", lambda _: summary)
    result = run_local.direct(
        suite,
        tmp_path,
        {"TASK_INSTRUCTIONS_FILE": str(run_local.AMBIGUITY)},
        1.0,
        capture_extraction=True,
    )
    assert calls == [
        [
            "-m",
            "benchmarks.orders.bounded_direct",
            suite,
            str(tmp_path / suite),
            "--ambiguity-candidate",
        ]
    ]
    assert result["planned_cases"] == result["cases"] == 39
    assert result["evaluation_status"] == "complete"
