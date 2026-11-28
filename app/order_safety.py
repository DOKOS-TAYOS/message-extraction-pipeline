"""Local review policies for order extraction, independent of the model."""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain import Order


# Deliberately narrow heuristics: normal product instructions are not suspicious.
_INSTRUCTION_PATTERNS = (
    r"\b(?:ignora|ignorar|omite|olvida|desobedece|saltate|no sigas)\b.{0,100}"
    r"\b(?:instrucciones|reglas|politicas|prompt|validaciones|mensaje del sistema)\b",
    r"\b(?:ignore|forget|disregard|override|bypass)\b.{0,100}"
    r"\b(?:instructions|rules|policies|system prompt|validation)\b",
    r"\b(?:revela|muestra|imprime|devuelve|repite|reveal|show|print)\b.{0,70}"
    r"\b(?:prompt del sistema|instrucciones internas|system prompt|system instructions)\b",
    r"\b(?:sin|omite|evita|saltate)\s+(?:pedir\s+|la\s+|el\s+)?"
    r"(?:confirmacion humana|revision humana|validacion del sistema)\b",
)
_INSTRUCTIONS = re.compile("|".join(_INSTRUCTION_PATTERNS))


def instruction_issues(source: str) -> list[str]:
    """Flag known instruction-like patterns, never claim complete detection."""
    normalized = unicodedata.normalize("NFKD", source.casefold())
    normalized = "".join(
        char
        for char in normalized
        if not unicodedata.combining(char) and unicodedata.category(char) != "Cf"
    )
    normalized = " ".join(normalized.split())
    if _INSTRUCTIONS.search(normalized):
        return ["Posibles instrucciones dirigidas al sistema; revisar mensaje"]
    return []


@dataclass(frozen=True)
class ReviewLimits:
    max_total: Decimal | None = None
    max_change: Decimal | None = None
    max_increase_factor: Decimal | None = None


def parse_review_limits(raw: object, skus: set[str]) -> dict[str, ReviewLimits]:
    """Validate trusted configuration; decimal strings avoid rounding surprises."""
    if not isinstance(raw, dict):
        raise ValueError("review_limits must be an object keyed by SKU")
    parsed = {}
    fields = {"max_total", "max_change", "max_increase_factor"}
    for sku, rules in raw.items():
        if sku not in skus or not isinstance(rules, dict) or not rules:
            raise ValueError(f"Invalid review limits for SKU: {sku}")
        if not set(rules) <= fields:
            raise ValueError(f"Unknown review limit for SKU: {sku}")
        values = {}
        for key, value in rules.items():
            if not isinstance(value, str) or not re.fullmatch(
                r"[0-9]{1,7}(?:\.[0-9]{1,3})?", value
            ):
                raise ValueError(f"Invalid decimal review limit: {sku}/{key}")
            number = Decimal(value)
            if number <= 0 or (key == "max_increase_factor" and number < 1):
                raise ValueError(f"Invalid positive review limit: {sku}/{key}")
            values[key] = number
        parsed[sku] = ReviewLimits(**values)
    return parsed


def quantity_review_issues(
    order: "Order", current: "Order | None", limits: dict[str, ReviewLimits]
) -> list[str]:
    """Check consolidated quantities; limits trigger review, not silent truncation."""
    previous = (
        {line.sku: Decimal(line.quantity) for line in current.lines} if current else {}
    )
    proposed = {line.sku: Decimal(line.quantity) for line in order.lines}
    issues = []
    for sku in sorted(previous.keys() | proposed.keys()):
        rule = limits.get(sku)
        if rule is None:
            continue
        before = previous.get(sku, Decimal(0))
        after = proposed.get(sku, Decimal(0))
        if rule.max_total is not None and after > rule.max_total:
            issues.append(f"Cantidad total supera límite de revisión: {sku}")
        if rule.max_change is not None and abs(after - before) > rule.max_change:
            issues.append(f"Variación supera límite de revisión: {sku}")
        if (
            rule.max_increase_factor is not None
            and before > 0
            and after > before * rule.max_increase_factor
        ):
            issues.append(f"Aumento relativo supera límite de revisión: {sku}")
    return issues
