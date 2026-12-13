"""Review-only correction of explicitly stated final quantities."""

import re

from app.domain import (
    Catalog,
    Extraction,
    Order,
    propose,
    quantity,
    quantity_supported,
    unit_key,
)

_TOTAL = re.compile(
    r"en total\s+(?:quiero|deja)\s+([0-9]+(?:[.,][0-9]+)?)\s+"
    r"([^\W\d_]+)\s+de\s+(.+?)\.?",
    re.IGNORECASE,
)
_TOTAL_ISSUE = "Operación contradictoria con cantidad total; revisar alcance"


def repair_total(
    result: Extraction,
    current: Order | None,
    source: str,
    catalog: Catalog,
    proposal: Order | None,
    issues: list[str],
) -> Order | None:
    """Repair a single grounded add/set contradiction without relaxing review."""
    if (
        result.intent != "modify"
        or current is None
        or proposal is None
        or result.delivery_date is not None
        or result.ambiguities
        or issues != [_TOTAL_ISSUE]
        or len(result.operations) != 1
        or "\n" in source
        or "\r" in source
    ):
        return proposal
    op = result.operations[0]
    match = _TOTAL.fullmatch(source.strip())
    if op.action != "add" or match is None or op.quantity is None or op.unit is None:
        return proposal
    amount, unit, mention = match.groups()
    product, issue = catalog.match(mention)
    extracted, extracted_issue = catalog.match(op.product)
    if (
        product is None
        or issue
        or extracted is None
        or extracted_issue
        or product.sku != extracted.sku
        or product.sku not in {line.sku for line in current.lines}
        or unit_key(unit) != unit_key(op.unit)
        or unit_key(unit) != unit_key(product.unit)
    ):
        return proposal
    try:
        if quantity(amount) != quantity(op.quantity) or not quantity_supported(
            op.model_copy(update={"evidence": source})
        ):
            return proposal
    except ValueError:
        return proposal
    fixed = result.model_copy(
        update={
            "operations": [op.model_copy(update={"action": "set"})],
        }
    )
    updated, new_issues = propose(fixed, current, source, catalog)
    if updated is None or new_issues or updated.delivery_date != proposal.delivery_date:
        return proposal
    old_lines = {line.sku: line for line in proposal.lines}
    new_lines = {line.sku: line for line in updated.lines}
    if old_lines.keys() != new_lines.keys() or any(
        old_lines[sku] != new_lines[sku] for sku in old_lines if sku != product.sku
    ):
        return proposal
    if new_lines[product.sku].unit != old_lines[product.sku].unit:
        return proposal
    return updated
