"""Regression coverage for catalog unit inflections without unit conversion."""

import pytest

from app.domain import Catalog, Extraction, Line, Operation, Order, Product, propose


def evaluate_unit(
    catalog_unit: str, message_unit: str, model_unit: str, amount: str = "2"
) -> tuple[Order | None, list[str]]:
    product = Product(sku="P001", name="Producto prueba", unit=catalog_unit, aliases=[])
    catalog = Catalog([product])
    source = f"Ponme 2 {message_unit} de Producto prueba"
    result = Extraction(
        intent="new",
        operations=[
            Operation(
                action="add",
                product=product.name,
                quantity=amount,
                unit=model_unit,
                evidence=source,
            )
        ],
        delivery_date=None,
        ambiguities=[],
        evidence=source,
    )
    return propose(result, None, source, catalog)


@pytest.mark.parametrize(
    ("catalog_unit", "message_unit", "model_unit"),
    [
        ("docena", "docenas", "docenas"),
        ("docena", "docenas", "docena"),
        ("docenas", "docena", "docena"),
        ("lata", "latas", "latas"),
        ("lata", "latas", "lata"),
        ("latas", "lata", "lata"),
    ],
)
def test_unit_inflection_keeps_catalog_unit(
    catalog_unit: str, message_unit: str, model_unit: str
) -> None:
    proposal, issues = evaluate_unit(catalog_unit, message_unit, model_unit)
    assert proposal == Order(
        lines=[Line(sku="P001", quantity="2", unit=catalog_unit)],
        delivery_date=None,
    )
    assert not issues


@pytest.mark.parametrize(
    ("catalog_unit", "other_unit"),
    [("docena", "unidades"), ("lata", "kg"), ("lata", "docenas")],
)
def test_no_implicit_unit_conversion(catalog_unit: str, other_unit: str) -> None:
    proposal, issues = evaluate_unit(catalog_unit, other_unit, other_unit)
    assert proposal is not None and not proposal.lines
    assert any("Unidad ausente o incompatible" in issue for issue in issues)


@pytest.mark.parametrize("unit", ["docena", "lata"])
def test_plural_evidence_still_checks_amount(unit: str) -> None:
    proposal, issues = evaluate_unit(unit, unit + "s", unit, amount="3")
    assert proposal is not None
    assert any("Cantidad/unidad sin evidencia" in issue for issue in issues)


def test_wrong_message_unit_is_not_supported_by_normalization() -> None:
    _, issues = evaluate_unit("docena", "unidades", "docena")
    assert any("Cantidad/unidad sin evidencia" in issue for issue in issues)
