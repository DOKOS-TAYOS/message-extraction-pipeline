"""Conservative review gates for explicit order semantics omitted by extraction."""

import re
import unicodedata
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain import Extraction, Order

_RELATIVE_DAY = r"(?:pasado\s+manana|manana|hoy)"
_NON_ISO_DELIVERY = re.compile(
    r"\bpara\s+(?:el\s+)?(?:"
    + _RELATIVE_DAY
    + r"\b|\d{1,2}[/.-]\d{1,2}(?![\w/]|\.\d|-\d))"
    r"|\b" + _RELATIVE_DAY + r"\s+(?:me|nos)\s+"
    r"(?:traes|trae|entregas|entrega|mandas|manda|envias|envia|llevas|lleva)\b"
)
_ISO_DELIVERY = re.compile(r"\bpara\s+(?:el\s+)?(\d{4}-\d{2}-\d{2})(?![\w/]|\.\d|-\d)")
_TOTAL = re.compile(r"\ben\s+total\b")
_DIRECTION = re.compile(r"\b(suma|anade|agrega|resta|descuenta)\s+[0-9]")


def _directions(text: str) -> set[str]:
    return {
        "subtract" if verb in {"resta", "descuenta"} else "add"
        for verb in _DIRECTION.findall(text)
    }


def _fold(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text.casefold())
    return " ".join(
        "".join(
            char
            for char in normalized
            if not unicodedata.combining(char) and unicodedata.category(char) != "Cf"
        ).split()
    )


def semantic_review_issues(
    result: "Extraction", current: "Order | None", source: str
) -> list[str]:
    """Flag narrow contradictions; never infer or silently rewrite an order."""
    if result.intent not in {"new", "modify"}:
        return []
    text = _fold(source)
    issues = []
    if _NON_ISO_DELIVERY.search(text):
        issues.append("Fecha de entrega relativa o ambigua; revisar mensaje")
    explicit = set(_ISO_DELIVERY.findall(text))
    if explicit and explicit != {result.delivery_date}:
        issues.append(
            "Fecha de entrega explícita omitida o contradictoria; revisar mensaje"
        )
    if result.intent == "modify" and current is not None:
        for op in result.operations:
            total_in_quote = _TOTAL.search(_fold(op.evidence))
            total_in_single_operation_batch = len(
                result.operations
            ) == 1 and _TOTAL.search(text)
            if op.action != "set" and (
                total_in_quote or total_in_single_operation_batch
            ):
                issues.append(
                    "Operación contradictoria con cantidad total; revisar alcance"
                )
                break
        for op in result.operations:
            directions = _directions(_fold(op.evidence))
            if not directions and len(result.operations) == 1:
                directions = _directions(text)
            if (
                op.action in {"add", "subtract"}
                and len(directions) == 1
                and op.action not in directions
            ):
                issues.append(
                    "Operación contradictoria con dirección de cantidad; revisar mensaje"
                )
                break
    return issues
