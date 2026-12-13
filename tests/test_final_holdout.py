"""Final holdout control checks without inspecting the reserved dataset."""

from pathlib import Path

import httpx
import pytest

from app.domain import Line, Order
from app.settings import Settings
from benchmarks.orders import bounded_direct
from benchmarks.orders.run_cloud import RequestGuard
from benchmarks.orders.run_final_holdout import policy_exceptions


def test_exact_line_removal_exception() -> None:
    a = Line(sku="P001", quantity="1", unit="kg")
    b = Line(sku="P002", quantity="2", unit="kg")
    case = {
        "current": Order(lines=[a, b], delivery_date=None),
        "expected_order": Order(lines=[a], delivery_date=None),
    }
    row = {
        "error": None,
        "exact": True,
        "review": False,
        "expected_review": True,
        "expected_intent": "modify",
    }
    assert policy_exceptions([case], [row]) == 1
    assert policy_exceptions([case], [{**row, "exact": False}]) == 0
    assert policy_exceptions([case], [{**row, "review": True}]) == 0
    changed = {
        **case,
        "expected_order": Order(
            lines=[a.model_copy(update={"quantity": "3"})],
            delivery_date=None,
        ),
    }
    assert policy_exceptions([changed], [row]) == 0


def test_deadline_before_request(tmp_path: Path) -> None:
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(500))
    ) as client:
        rows, status = bounded_direct.run_cases(
            [{}],
            client,
            Settings(),
            None,
            tmp_path,
            capture_extraction=False,
            deadline=0.0,
        )
    assert rows == []
    assert status == "stopped: deadline"


def test_final_guard_limit() -> None:
    guard = RequestGuard("https://api.openai.com/v1", call_limit=75)
    body = {
        "model": "gpt-6-luna",
        "store": False,
        "instructions": "synthetic",
        "input": "{}",
        "max_output_tokens": 2000,
        "text": {"format": {"strict": True}},
    }
    request = httpx.Request("POST", "https://api.openai.com/v1/responses", json=body)
    for _ in range(75):
        guard.check(request)
    with pytest.raises(ValueError):
        guard.check(request)
    assert guard.calls == 75
