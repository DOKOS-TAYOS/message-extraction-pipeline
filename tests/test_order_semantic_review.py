"""Regression tests for review-only guards against omitted dates and action mismatch."""

from typing import Literal

import pytest

from app.domain import Catalog, Extraction, Line, Operation, Order, Product, propose
from scripts.evaluation_report import issue_codes


@pytest.fixture
def catalog() -> Catalog:
    return Catalog(
        [Product(sku="P001", name="Tomate pera", unit="kg", aliases=[])]
    )


def evaluate(
    catalog: Catalog,
    source: str,
    *,
    evidence: str = "1 kg de tomate pera",
    quantity: str = "1",
    action: Literal["add", "set", "subtract"] = "add",
    intent: Literal["new", "modify"] = "new",
    current: Order | None = None,
    delivery_date: str | None = None,
) -> tuple[Order | None, list[str]]:
    result = Extraction(
        intent=intent,
        operations=[
            Operation(
                action=action,
                product="tomate pera",
                quantity=quantity,
                unit="kg",
                evidence=evidence,
            )
        ],
        delivery_date=delivery_date,
        ambiguities=[],
        evidence=source,
    )
    return propose(result, current, source, catalog)


@pytest.mark.parametrize(
    ("source", "delivery_date"),
    [
        ("Ponme 1 kg de tomate pera para mañana", None),
        ("Mañana me traes 1 kg de tomate pera", None),
        ("Para el 3/4 apunta 1 kg de tomate pera", None),
        ("Ponme 1 kg de tomate pera para mañana.", "2026-12-11"),
        ("Ponme 1 kg de tomate pera para el 2026-12-01.", None),
        ("Ponme 1 kg de tomate pera para el 2026-12-01", "2026-12-02"),
    ],
)
def test_delivery_mention_requires_review(
    catalog: Catalog, source: str, delivery_date: str | None
) -> None:
    order, issues = evaluate(catalog, source, delivery_date=delivery_date)
    assert order == Order(
        lines=[Line(sku="P001", quantity="1", unit="kg")],
        delivery_date=delivery_date,
    )
    assert "delivery_date_mention" in issue_codes(issues, 0)


@pytest.mark.parametrize(
    ("source", "delivery_date"),
    [
        ("Ponme 1 kg de tomate pera", None),
        ("En total quiero 1 kg de tomate pera", None),
        ("Ponme 1 kg de tomate pera por la mañana", None),
        ("Ponme 1 kg de tomate pera para el 2026-12-01.", "2026-12-01"),
    ],
)
def test_grounded_new_order_remains_eligible(
    catalog: Catalog, source: str, delivery_date: str | None
) -> None:
    order, issues = evaluate(catalog, source, delivery_date=delivery_date)
    assert order is not None
    assert not issues


def test_relative_date_with_existing_snapshot(catalog: Catalog) -> None:
    current = Order(
        lines=[Line(sku="P001", quantity="3", unit="kg")],
        delivery_date="2026-12-11",
    )
    order, issues = evaluate(
        catalog,
        "Añade 1 kg de tomate pera para mañana",
        intent="modify",
        current=current,
        delivery_date=current.delivery_date,
    )
    assert order is not None
    assert "delivery_date_mention" in issue_codes(issues, 0)


@pytest.mark.parametrize("action", ["add", "subtract", "set"])
def test_total_is_not_increment(
    catalog: Catalog, action: Literal["add", "subtract", "set"]
) -> None:
    current = Order(
        lines=[Line(sku="P001", quantity="5", unit="kg")], delivery_date=None
    )
    order, issues = evaluate(
        catalog,
        "En total deja 4 kg de tomate pera",
        evidence="4 kg de tomate pera",
        quantity="4",
        action=action,
        intent="modify",
        current=current,
    )
    assert order is not None
    assert order.lines[0].quantity == {"add": "9", "subtract": "1", "set": "4"}[action]
    if action == "set":
        assert not issues
    else:
        assert "operation_semantics" in issue_codes(issues, 0)


def test_normal_increment_is_unchanged(catalog: Catalog) -> None:
    current = Order(
        lines=[Line(sku="P001", quantity="3", unit="kg")], delivery_date=None
    )
    order, issues = evaluate(
        catalog, "Añade 1 kg de tomate pera", intent="modify", current=current
    )
    assert order is not None and order.lines[0].quantity == "4"
    assert not issues


def test_commercial_query_is_not_forced_into_order_review(catalog: Catalog) -> None:
    source = "¿Abrís para mañana?"
    result = Extraction(
        intent="non_order",
        operations=[],
        delivery_date=None,
        ambiguities=[],
        evidence=source,
    )
    assert propose(result, None, source, catalog) == (None, [])
