from __future__ import annotations

import pytest

from app.domain import Catalog, Extraction, Line, Operation, Order, Product, propose


def catalog(*, shared_alias: bool = False) -> Catalog:
    return Catalog(
        [
            Product(
                sku="P001",
                name="Tomate pera",
                unit="kg",
                aliases=["tomate"] if shared_alias else ["pera"],
            ),
            Product(
                sku="P002",
                name="Tomate rama",
                unit="kg",
                aliases=["tomate"] if shared_alias else ["rama"],
            ),
        ]
    )


def extraction(
    source: str,
    *,
    evidence: str | None = None,
    intent: str = "new",
    product: str = "Tomate pera",
    operation_evidence: str | None = None,
    action: str = "add",
    quantity: str | None = "2",
    unit: str | None = "kg",
) -> Extraction:
    quote = source if evidence is None else evidence
    operation_quote = source if operation_evidence is None else operation_evidence
    return Extraction(
        intent=intent,
        operations=[
            Operation(
                action=action,
                product=product,
                quantity=quantity,
                unit=unit,
                evidence=operation_quote,
            )
        ],
        delivery_date=None,
        ambiguities=[],
        evidence=quote,
    )


def open_order(*, sku: str = "P001", include_second: bool = False) -> Order:
    lines = [Line(sku=sku, quantity="1", unit="kg")]
    if include_second:
        second_sku = "P002" if sku == "P001" else "P001"
        lines.append(Line(sku=second_sku, quantity="4", unit="kg"))
    return Order(lines=lines, delivery_date=None)


@pytest.mark.parametrize(
    ("intent_evidence", "should_match"),
    [
        ("Ponme 2 kg de tomate pera", True),
        ("Ponme 2   kg\nde tomate pera", True),
        ("«Ponme 2 kg de tomate pera»", True),
        ("«Ponme 2, kg de tomate pera»", False),
        ("«Ponme 3 kg de tomate pera»", False),
        ("«No pongas 2 kg de tomate pera»", False),
    ],
)
def test_intent_evidence_allows_only_whitespace_and_outer_guillemets(
    intent_evidence: str, should_match: bool
) -> None:
    source = "Ponme 2 kg de tomate pera"
    result = extraction(source, evidence=intent_evidence)

    _, issues = propose(result, None, source, catalog())

    assert ("Falta evidencia textual de la intención" not in issues) is should_match


def test_intent_whitespace_fallback_does_not_normalize_operation_evidence() -> None:
    source = "Ponme 2 kg de tomate pera"
    result = extraction(
        source,
        evidence="Ponme 2   kg\nde tomate pera",
        operation_evidence="Ponme 2   kg\nde tomate pera",
    )

    _, issues = propose(result, None, source, catalog())

    assert "Falta evidencia textual de la intención" not in issues
    assert "Operación sin evidencia textual" in issues


def test_contextual_sku_accepts_unique_catalog_alias_on_existing_line() -> None:
    source = "Agrega 2 kg mas de pera"
    result = extraction(
        source,
        intent="modify",
        product="P001",
        operation_evidence=source,
    )

    proposal, issues = propose(
        result, open_order(include_second=True), source, catalog()
    )

    assert proposal is not None
    assert proposal.lines == [
        Line(sku="P001", quantity="3", unit="kg"),
        Line(sku="P002", quantity="4", unit="kg"),
    ]
    assert not any("Producto no explícito" in issue for issue in issues)


@pytest.mark.parametrize(
    ("source", "action", "quantity", "unit"),
    [
        pytest.param("Agrega 2 kg mas", "add", "2", "kg", id="no-product"),
        pytest.param(
            "Agrega 2 kg de pepino", "add", "2", "kg", id="unknown-product-add"
        ),
        pytest.param(
            "Quita el pepino", "remove", None, None, id="unknown-product-remove"
        ),
    ],
)
def test_contextual_sku_requires_a_recognized_alias_with_multiple_open_lines(
    source: str,
    action: str,
    quantity: str | None,
    unit: str | None,
) -> None:
    result = extraction(
        source,
        intent="modify",
        product="P001",
        operation_evidence=source,
        action=action,
        quantity=quantity,
        unit=unit,
    )

    _, issues = propose(result, open_order(include_second=True), source, catalog())

    assert (
        "Producto no explícito en la evidencia; comprobar referencia contextual"
        in issues
    )


def test_contextual_sku_rejects_alias_shared_by_catalog_products() -> None:
    source = "Agrega 2 kg mas de tomate"
    result = extraction(
        source,
        intent="modify",
        product="P001",
        operation_evidence=source,
    )

    proposal, issues = propose(result, open_order(), source, catalog(shared_alias=True))

    assert proposal is not None
    assert proposal.lines == [Line(sku="P001", quantity="3", unit="kg")]
    assert (
        "Producto no explícito en la evidencia; comprobar referencia contextual"
        in issues
    )


def test_contextual_sku_rejects_sku_absent_from_open_order() -> None:
    source = "Agrega 2 kg mas"
    result = extraction(
        source,
        intent="modify",
        product="P001",
        operation_evidence=source,
    )

    proposal, issues = propose(result, open_order(sku="P002"), source, catalog())

    assert proposal is not None
    assert proposal.lines == [
        Line(sku="P002", quantity="1", unit="kg"),
        Line(sku="P001", quantity="2", unit="kg"),
    ]
    assert (
        "Producto no explícito en la evidencia; comprobar referencia contextual"
        in issues
    )


@pytest.mark.parametrize(
    "operation_evidence",
    ["", "Pon 99 kg mas de pera"],
)
def test_contextual_sku_requires_literal_valid_operation_evidence(
    operation_evidence: str,
) -> None:
    source = "Agrega 2 kg mas de pera"
    result = extraction(
        source,
        intent="modify",
        product="P001",
        operation_evidence=operation_evidence,
    )

    proposal, issues = propose(result, open_order(), source, catalog())

    assert proposal is not None
    assert proposal.lines == [Line(sku="P001", quantity="3", unit="kg")]
    assert "Operación sin evidencia textual" in issues
    assert (
        "Producto no explícito en la evidencia; comprobar referencia contextual"
        in issues
    )


def test_new_order_cannot_use_contextual_sku_without_review() -> None:
    source = "Agrega 2 kg mas de pera"
    result = extraction(
        source,
        intent="new",
        product="P001",
        operation_evidence=source,
    )

    proposal, issues = propose(result, None, source, catalog())

    assert proposal is not None
    assert proposal.lines == [Line(sku="P001", quantity="2", unit="kg")]
    assert (
        "Producto no explícito en la evidencia; comprobar referencia contextual"
        in issues
    )


def test_ambiguous_request_keeps_human_review_with_contextual_sku() -> None:
    source = "Agrega 2 kg mas de pera"
    result = extraction(
        source,
        intent="ambiguous",
        product="P001",
        operation_evidence=source,
    )

    proposal, issues = propose(result, open_order(), source, catalog())

    assert proposal is None
    assert "Intención ambigua" in issues
