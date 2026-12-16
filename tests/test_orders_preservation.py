"""Offline parity at the orders provider boundary, against the frozen baseline."""

import hashlib
import runpy
from itertools import count
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from app import llm, privacy
from app.domain import Catalog, Extraction, Line, Order, Product
from app.order_task import validate_result
from app.providers import StructuredRequest
from app.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests" / "fixtures" / "baseline_orders_llm.py"
# Git blob IDs at 086cae965575cdb34e6ea7d5ca09d58cce180a61.
# Changing these requires a deliberate order regression review.
FROZEN = {
    "app/domain.py": "18adb259b397e491e8b78be0a01997d61a73b5a8",
    "app/order_task.py": "52a41e72c7505aa722da0ac774556d8cf95cc114",
    "app/order_review.py": "4ca7d199d5df4453c8c9ac1bac4e0c528f25ad76",
    "app/order_safety.py": "8ba9d4ad098e29899d18c0440ff94fdb7680f5e7",
    "app/order_dates.py": "62cc3e1983e854dfff61cda1124a15fa0cd39f65",
    "app/order_totals.py": "b69946860fe34c5a354b4ea1ca22281e38407d83",
    "app/pipeline.py": "3583d72fe88e8b20cc8e92c300ebb43c952ecc22",
    "app/privacy.py": "edb9ebe012d5386275c49993ed715aa8484dc772",
    "app/providers.py": "29257aa5f7aff8a9d02adaa7dbd5439cbac101ca",
}


def git_blob(path: Path) -> str:
    content = path.read_text(encoding="utf-8").encode("utf-8")
    return hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest()


def test_order_quality_modules_unchanged() -> None:
    for path, digest in FROZEN.items():
        assert git_blob(ROOT / path) == digest, path
    assert git_blob(BASELINE) == "a6f73f5a7d84812f87297684256af515e66c29ae"


class CapturingProvider:
    def __init__(self, intent: str) -> None:
        self.intent = intent
        self.requests = []

    def generate(self, model: str, request: StructuredRequest):
        self.requests.append(
            (
                model,
                request.instructions,
                request.data,
                request.schema.model_json_schema(),
                request.name,
            )
        )
        evidence = request.data["messages"][0]["text"]
        result = Extraction.model_validate(
            {
                "intent": self.intent,
                "operations": [
                    {
                        "action": "add",
                        "product": "tomate pera",
                        "quantity": "3",
                        "unit": "kg",
                        "evidence": evidence,
                    }
                ],
                "delivery_date": None,
                "ambiguities": [],
                "evidence": evidence,
            }
        )
        return result, {"input_tokens": 17, "output_tokens": 9}


@pytest.mark.parametrize(
    ("intent", "existing", "extra"),
    [
        ("new", False, ""),
        ("modify", True, ""),
        ("ambiguous", True, "Priorizar revisión"),
    ],
)
def test_frozen_facade_matches_current_requests_and_results(
    monkeypatch: pytest.MonkeyPatch, intent: str, existing: bool, extra: str
) -> None:
    original = runpy.run_path(str(BASELINE))
    settings = Settings(extra_instructions=extra)
    catalog = Catalog(
        [Product(sku="P001", name="tomate pera", unit="kg", aliases=["tomate"])]
    )
    current = (
        Order(lines=[Line(sku="P001", quantity="2", unit="kg")], delivery_date=None)
        if existing
        else None
    )
    customer = "synthetic-sender"
    raw = [{"ts": 1797168600, "text": "synthetic-sender: 3 kg de tomate pera mañana"}]
    expected = original["prepare"](raw, customer, settings.timezone)
    actual = llm.prepare(raw, customer, settings.timezone)
    assert actual == expected
    assert llm.prompt_version(settings) == original["prompt_version"](settings)

    def evaluate(extract, messages):
        ids = count(1)
        monkeypatch.setattr(privacy, "uuid4", lambda: UUID(int=next(ids)))
        provider = CapturingProvider(intent)
        transport = httpx.MockTransport(lambda _: pytest.fail("HTTP"))
        with httpx.Client(transport=transport) as client:
            response, usage = extract(
                client,
                settings,
                settings.model,
                messages,
                current,
                catalog,
                customer=customer,
                provider=provider,
            )
        draft = validate_result(
            response, current, raw[0]["text"], catalog, messages=messages
        )
        assert customer not in str(provider.requests)
        assert response.evidence == raw[0]["text"]
        return provider.requests, response, usage, draft

    assert evaluate(original["extract"], expected) == evaluate(llm.extract, actual)
