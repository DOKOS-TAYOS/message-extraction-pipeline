"""Date candidate: calendar anchoring, conservative scope and no review bypass."""

import json
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from app.domain import Catalog, Extraction, Operation, Order, Product, propose
from app.order_dates import relative_delivery_date
from app.order_task import validate_result
from app.settings import Settings
from app.store import Store
from app.worker import process_one
from benchmarks.orders.date_candidate import fill_draft_date, tomorrow_date
from scripts.evaluate import evaluate_case


def message(text: str, date: str = "2026-12-31T23:59:00+01:00") -> dict:
    return {"text": text, "date": date}


@pytest.mark.parametrize(
    "text",
    [
        "Ponme 1 kg de tomate para mañana",
        "Mañana me traes 1 kg de tomate",
        "Hola, va lista para mañana:",
    ],
)
def test_direct_tomorrow(text: str) -> None:
    assert tomorrow_date([message(text)]) == "2027-01-01"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Ponme 1 kg de tomate para hoy", "2026-12-31"),
        ("Hoy me traes 1 kg de tomate", "2026-12-31"),
        ("Ponme 1 kg de tomate para mañana", "2027-01-01"),
        ("Pedido nuevo para mañana: 9 kilogramos de limones", "2027-01-01"),
        ("Ponme 1 kg de tomate para pasado mañana", "2027-01-02"),
        ("Pasado mañana me traes 1 kg de tomate", "2027-01-02"),
        ("Para pasado mañana, enviad 6 packs de yogures", "2027-01-02"),
        ("Para hoy, enviad 1 kg de tomate", "2026-12-31"),
        ("Para pasado mañana, enviad 11.5 kg de tomate", "2027-01-02"),
    ],
)
def test_relative_delivery_date_uses_local_message_day(
    text: str, expected: str
) -> None:
    assert relative_delivery_date([message(text)]) == expected


@pytest.mark.parametrize(
    "text",
    [
        "No me traigas tomate para hoy",
        "Si hay tomate, ponme 1 kg para hoy",
        "Quizá para mañana me traes tomate",
        "Tomate para hoy o mañana",
        "Tomate para hoy, mejor mañana",
        "Tomate para hoy y el viernes",
        "Tomate para hoy y la semana que viene",
        "Tomate para hoy y para el 21.12.",
        "Tomate para pasado mañana y entrega el 21.12.",
        "Tomate para hoy y el día 21.",
        "Tomate para hoy, entrega el 21 de diciembre.",
        "Tomate para hoy; cambiamos la entrega después",
        "Cuando puedas, entrega el tomate para hoy",
        "Cambia la entrega para hoy",
        "Por la mañana me traes tomate",
        "Tomate para ayer",
        "Mejor cambia a para hoy",
    ],
)
def test_relative_delivery_date_rejects_uncertain_or_changed_scope(text: str) -> None:
    assert relative_delivery_date([message(text)]) is None


def test_expansion_is_single_message_but_tomorrow_compatibility_is_preserved() -> None:
    messages = [message("Tomate para hoy"), message("1 kg de tomate")]
    assert relative_delivery_date(messages) is None
    assert (
        relative_delivery_date(
            [message("Lista para mañana:"), message("1 kg de tomate")]
        )
        == "2027-01-01"
    )


def test_uses_message_day_not_batch_end_or_utc() -> None:
    assert (
        tomorrow_date(
            [
                message("Lista para mañana:", "2028-02-28T00:01:00+01:00"),
                message("1 kg de tomate", "2028-02-29T01:00:00+01:00"),
            ]
        )
        == "2028-02-29"
    )


@pytest.mark.parametrize(
    "messages",
    [
        [message("No me traigas tomate para mañana")],
        [message("Si hay tomate, ponme 1 kg para mañana")],
        [message("Tomate para pasado mañana")],
        [message("Tomate para mañana o el viernes")],
        [message("Tomate para mañana"), message("Mejor para el 15/01")],
        [message("Tomate para mañana"), message("Leche para mañana")],
        [message("Por la mañana me traes tomate")],
        [message("Tomate para mañana", "2026-12-31T23:59:00")],
        [message("Tomate para mañana", "invalid")],
        [message("Tomate para mañana", "9999-12-31T23:59:00+01:00")],
    ],
)
def test_declines_uncertain_dates(messages: list[dict]) -> None:
    assert tomorrow_date(messages) is None


def test_only_reviewed_missing_date_draft() -> None:
    proposal = {"delivery_date": None, "lines": [{"sku": "P001"}]}
    args = {
        "intent": "new",
        "current": None,
        "review": True,
        "issue_codes": ["delivery_date_mention"],
        "messages": [message("Tomate para mañana")],
    }
    assert fill_draft_date(proposal, **args) == {
        **proposal,
        "delivery_date": "2027-01-01",
    }
    assert proposal["delivery_date"] is None
    for changes in (
        {"review": False},
        {"intent": "modify"},
        {"intent": "ambiguous"},
        {"current": proposal},
        {"issue_codes": []},
    ):
        assert fill_draft_date(proposal, **{**args, **changes}) is proposal
    existing = {**proposal, "delivery_date": "2027-01-03"}
    assert fill_draft_date(existing, **args) is existing
    empty = {**proposal, "lines": []}
    assert fill_draft_date(empty, **args) is empty


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Tomate para hoy", "2026-12-31"),
        ("Tomate para mañana", "2027-01-01"),
        ("Tomate para pasado mañana", "2027-01-02"),
    ],
)
def test_fill_draft_date_only_changes_missing_delivery_date(
    text: str, expected: str
) -> None:
    proposal = {"delivery_date": None, "lines": [{"sku": "P001", "qty": "1"}]}
    result = fill_draft_date(
        proposal,
        intent="new",
        current=None,
        review=True,
        issue_codes=["delivery_date_mention"],
        messages=[message(text)],
    )
    assert result == {**proposal, "delivery_date": expected}
    assert result["lines"] == proposal["lines"]


SOURCE = "Ponme 1 kg de tomate pera para mañana"
MESSAGE_DATE = "2026-12-10T10:00:00+01:00"


def order_catalog() -> Catalog:
    return Catalog(
        [
            Product(sku="P001", name="Tomate pera", unit="kg", aliases=["tomate pera"]),
        ]
    )


def extraction() -> Extraction:
    return Extraction(
        intent="new",
        delivery_date=None,
        evidence=SOURCE,
        ambiguities=[],
        operations=[
            Operation(
                action="add",
                product="tomate pera",
                quantity="1",
                unit="kg",
                evidence="1 kg de tomate pera",
            )
        ],
    )


def test_integrated_validation_only_fills_reviewed_draft() -> None:
    result = extraction()
    catalog = order_catalog()
    before, issues = propose(result, None, SOURCE, catalog)
    after, after_issues = validate_result(
        result, None, SOURCE, catalog, messages=[message(SOURCE, MESSAGE_DATE)]
    )
    assert before is not None and after is not None
    assert before.delivery_date is None
    assert after.delivery_date == "2026-12-11"
    assert after.lines == before.lines
    assert after_issues == issues and issues
    assert result.delivery_date is None
    assert validate_result(result, None, SOURCE, catalog) == (before, issues)
    assert validate_result(
        result, None, SOURCE, catalog, messages=[message("Otra petición", MESSAGE_DATE)]
    ) == (before, issues)


@pytest.mark.parametrize("provider", ["llama_cpp", "openai"])
def test_worker_and_evaluator_share_date_completion(
    tmp_path: Path, provider: str
) -> None:
    result = extraction()
    catalog = order_catalog()
    model = "qwen3.5-4b" if provider == "llama_cpp" else "gpt-6-luna"
    settings = Settings(
        data=tmp_path,
        demo=False,
        auto_accept=True,
        debounce=0,
        max_wait=0,
        ai_provider=provider,
        model=model,
        api_key="synthetic-key",
        ai_base_url="http://127.0.0.1:8080/v1" if provider == "llama_cpp" else "",
    )
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        if provider == "openai":
            assert request.url.path == "/v1/responses"
            return httpx.Response(
                200,
                json={
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "content": [
                                {
                                    "type": "output_text",
                                    "text": result.model_dump_json(),
                                }
                            ],
                        }
                    ],
                    "usage": {"input_tokens": 10, "output_tokens": 5},
                },
            )
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": result.model_dump_json()},
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    store = Store(tmp_path / "orders.sqlite3")
    timestamp = int(datetime.fromisoformat(MESSAGE_DATE).timestamp())
    assert store.ingest([("m1", "synthetic-date", SOURCE, timestamp)]) == 1
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert process_one(store, settings, catalog, client)
        job = store.list_rows("SELECT state,proposed,result FROM jobs")[0]
        assert job["state"] == "review"
        proposed = Order.model_validate_json(job["proposed"])
        assert proposed.delivery_date == "2026-12-11"
        assert json.loads(job["result"])["extraction"]["delivery_date"] is None
        event = store.list_rows(
            "SELECT data FROM flow_events WHERE phase='validation_finished'"
        )[0]
        assert json.loads(event["data"])["relative_date_filled"] is True

        case = {
            "case_id": "date-test",
            "category": "date",
            "line": 1,
            "messages": [message(SOURCE, MESSAGE_DATE)],
            "source": SOURCE,
            "current": None,
            "expected_intent": "new",
            "expected_order": proposed,
            "expected_review": True,
        }
        row = evaluate_case(
            case, client, settings, model, catalog, capture_extraction=True
        )
    assert len(requests) == 2
    assert row["error"] is None
    assert row["exact"] and row["review"]
    assert row["proposed_order"] == proposed.model_dump()
    assert row["extraction"]["delivery_date"] is None
