"""Review rules must not become weaker during worker decomposition."""

from unittest.mock import Mock

from app.domain import Catalog, Extraction, Line, Order
from app.order_processing import fallback_improves, review_alternatives


def extraction(intent: str) -> Extraction:
    return Extraction.model_validate(
        {
            "intent": intent,
            "operations": [],
            "delivery_date": None,
            "ambiguities": [],
            "evidence": "",
        }
    )


def order(quantity: str) -> Order:
    return Order(
        lines=[Line(sku="P001", quantity=quantity, unit="kg")], delivery_date=None
    )


def test_fallback_keeps_usable_ambiguous_proposal() -> None:
    primary = extraction("ambiguous")
    proposal = order("3")
    assert not fallback_improves(
        primary, proposal, ["scope"], extraction("cancel"), order("0"), []
    )
    assert not fallback_improves(
        primary, proposal, ["scope"], extraction("modify"), None, []
    )
    assert fallback_improves(
        primary, proposal, ["scope"], extraction("modify"), order("4"), []
    )
    assert not fallback_improves(
        primary, proposal, ["scope"], extraction("modify"), order("4"), ["scope"]
    )


def test_primary_ambiguity_preserves_both_review_scopes() -> None:
    applied, new = order("4"), order("1")
    validator = Mock(side_effect=[(applied, ["scope"]), (new, ["date"])])
    issues = ["scope"]
    proposal, options = review_alternatives(
        extraction("modify"),
        order("2"),
        issues,
        order("3"),
        "synthetic",
        Mock(spec=Catalog),
        primary_ambiguous=True,
        use_default_validator=True,
        validate_order=validator,
    )
    assert proposal == applied
    assert options == {"apply": applied, "new": new}
    assert issues == ["scope", "Nuevo pedido: date"]
    assert validator.call_args_list[0].args[0].intent == "ambiguous"
    assert validator.call_args_list[1].kwargs == {"ambiguous_as_new": True}


def test_custom_validator_does_not_invoke_default_scope_logic() -> None:
    proposal = order("3")
    validator = Mock()
    result = review_alternatives(
        extraction("ambiguous"),
        proposal,
        [],
        order("2"),
        "synthetic",
        Mock(spec=Catalog),
        primary_ambiguous=True,
        use_default_validator=False,
        validate_order=validator,
    )
    assert result == (proposal, None)
    validator.assert_not_called()
