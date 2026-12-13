"""Date candidate: calendar anchoring, conservative scope and no review bypass."""

import pytest

from benchmarks.orders.date_candidate import fill_draft_date, tomorrow_date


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


def test_uses_message_day_not_batch_end_or_utc() -> None:
    assert tomorrow_date([
        message("Lista para mañana:", "2028-02-28T00:01:00+01:00"),
        message("1 kg de tomate", "2028-02-29T01:00:00+01:00"),
    ]) == "2028-02-29"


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
        "intent": "new", "current": None, "review": True,
        "issue_codes": ["delivery_date_mention"],
        "messages": [message("Tomate para mañana")],
    }
    assert fill_draft_date(proposal, **args) == {**proposal, "delivery_date": "2027-01-01"}
    assert proposal["delivery_date"] is None
    for changes in (
        {"review": False}, {"intent": "modify"}, {"intent": "ambiguous"},
        {"current": proposal}, {"issue_codes": []},
    ):
        assert fill_draft_date(proposal, **{**args, **changes}) is proposal
    existing = {**proposal, "delivery_date": "2027-01-03"}
    assert fill_draft_date(existing, **args) is existing
    empty = {**proposal, "lines": []}
    assert fill_draft_date(empty, **args) is empty
