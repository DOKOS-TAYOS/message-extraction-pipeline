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
) -> Extraction:
    quote = source if evidence is None else evidence
    operation_quote = source if operation_evidence is None else operation_evidence
    return Extraction(
        intent=intent,
        operations=[
            Operation(
                action="add",
                product=product,
                quantity="2",
                unit="kg",
                evidence=operation_quote,
            )
        ],
        delivery_date=None,
        ambiguities=[],
        evidence=quote,
    )


def open_order(*, sku: str = "P001") -> Order:
    return Order(lines=[Line(sku=sku, quantity="1", unit="kg")], delivery_date=None)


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

    proposal, issues = propose(result, open_order(), source, catalog())

    assert proposal is not None
    assert proposal.lines == [Line(sku="P001", quantity="3", unit="kg")]
    assert not any("Producto no explícito" in issue for issue in issues)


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
