"""Order-specific processing decisions, independent of the worker lifecycle."""

from collections.abc import Callable

from app.domain import Catalog, Extraction, Order


def fallback_improves(
    primary: Extraction,
    proposal: Order | None,
    issues: list[str],
    alternate: Extraction,
    alternate_proposal: Order | None,
    alternate_issues: list[str],
) -> bool:
    """A fallback must not discard an ambiguous, usable primary proposal."""
    return len(alternate_issues) < len(issues) and not (
        primary.intent == "ambiguous"
        and proposal is not None
        and (alternate_proposal is None or alternate.intent == "cancel")
    )


def review_alternatives(
    result: Extraction,
    proposal: Order | None,
    issues: list[str],
    current: Order | None,
    source: str,
    catalog: Catalog,
    *,
    primary_ambiguous: bool,
    use_default_validator: bool,
    validate_order: Callable[..., tuple[Order | None, list[str]]],
) -> tuple[Order | None, dict[str, Order | None] | None]:
    """Preserve both scopes for ambiguous orders; append their review issues."""
    if not (
        current
        and use_default_validator
        and (
            result.intent == "ambiguous"
            or (primary_ambiguous and result.intent in ("new", "modify"))
        )
    ):
        return proposal, None
    # A fallback must not silently decide the scope of an ambiguous order.
    draft_result = result
    if result.intent != "ambiguous":
        draft_result = result.model_copy(update={"intent": "ambiguous"})
        proposal, apply_issues = validate_order(draft_result, current, source, catalog)
        issues.extend(issue for issue in apply_issues if issue not in issues)
    new_proposal, new_issues = validate_order(
        draft_result, current, source, catalog, ambiguous_as_new=True
    )
    issues.extend(
        f"Nuevo pedido: {issue}" for issue in new_issues if issue not in issues
    )
    return proposal, {"apply": proposal, "new": new_proposal}
