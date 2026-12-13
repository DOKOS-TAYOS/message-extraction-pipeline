"""Conservative final-total candidate, without a model or network."""

import pytest

from app.domain import Catalog, Extraction, Line, Operation, Order, Product, propose
from app.order_task import validate_result
from benchmarks.orders.total_candidate import repair_total


@pytest.fixture
def catalog() -> Catalog:
    return Catalog(
        [
            Product(sku="P001", name="Tomate pera", unit="kg", aliases=["tomate pera"]),
            Product(sku="P002", name="Patata", unit="kg", aliases=["patata"]),
        ]
    )


@pytest.mark.parametrize(
    ("text", "action", "amount", "product", "expected"),
    [
        ("En total quiero 1 kg de tomate pera", "add", "1", "tomate pera", True),
        ("En total deja 2 kg de tomate pera.", "add", "2", "tomate pera", True),
        ("En total quiero 1 kg de tomate pera", "set", "1", "tomate pera", False),
        ("En total quiero 1 kg de tomate pera", "subtract", "1", "tomate pera", False),
        ("En total quiero 1 kg de tomate pera", "add", "2", "tomate pera", False),
        ("No quiero en total 1 kg de tomate pera", "add", "1", "tomate pera", False),
        (
            "En total quiero 1 kg de tomate pera\nAñade 2 kg de patata",
            "add",
            "1",
            "tomate pera",
            False,
        ),
        ("En total quiero 1 kg de tomate pera", "add", "1", "patata", False),
        ("En total quiero 1.500 kg de tomate pera", "add", "1.5", "tomate pera", False),
    ],
)
def test_total_repair(
    catalog: Catalog,
    text: str,
    action: str,
    amount: str,
    product: str,
    expected: bool,
) -> None:
    current = Order(
        lines=[
            Line(sku="P001", quantity="5", unit="kg"),
            Line(sku="P002", quantity="2", unit="kg"),
        ],
        delivery_date="2026-12-11",
    )
    result = Extraction(
        intent="modify",
        delivery_date=None,
        evidence=text,
        ambiguities=[],
        operations=[
            Operation(
                action=action,
                product=product,
                quantity=amount,
                unit="kg",
                evidence=text,
            )
        ],
    )
    before, issues = propose(result, current, text, catalog)
    original_issues = list(issues)
    after = repair_total(result, current, text, catalog, before, issues)
    assert (after != before) is expected
    diagnostics: dict[str, bool] = {}
    integrated, integrated_issues = validate_result(
        result, current, text, catalog, diagnostics=diagnostics
    )
    assert integrated == after
    assert integrated_issues == original_issues
    assert diagnostics == {"explicit_total_corrected": expected}
    assert issues == original_issues
    assert result.operations[0].action == action
    if expected:
        assert after is not None and before is not None
        assert after.lines == [
            Line(sku="P001", quantity=amount, unit="kg"),
            Line(sku="P002", quantity="2", unit="kg"),
        ]
        assert after.delivery_date == current.delivery_date
        assert issues
