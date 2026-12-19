"""Strict LLM contract and deterministic order validation."""

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, ConfigDict
from rapidfuzz import fuzz, process

from app.order_review import semantic_review_issues
from app.order_safety import (
    instruction_issues,
    parse_review_limits,
    quantity_review_issues,
)
from app.privacy import Masking


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Operation(Strict):
    action: Literal["add", "set", "subtract", "remove"]
    product: str
    quantity: str | None
    unit: str | None
    evidence: str


class Extraction(Strict):
    intent: Literal["new", "modify", "cancel", "non_order", "ambiguous"]
    operations: list[Operation]
    delivery_date: str | None
    ambiguities: list[str]
    evidence: str


class Line(Strict):
    sku: str
    quantity: str
    unit: str


class Order(Strict):
    lines: list[Line]
    delivery_date: str | None


def normalize(s: str) -> str:
    s = "".join(
        c
        for c in unicodedata.normalize("NFKD", s.casefold())
        if not unicodedata.combining(c)
    )
    return " ".join(re.findall(r"\w+", s))


UNIT_ALIASES = {
    "kg": "kg",
    "kilo": "kg",
    "kilos": "kg",
    "kilogramo": "kg",
    "kilogramos": "kg",
    "g": "g",
    "gramos": "g",
    "caja": "caja",
    "cajas": "caja",
    "ud": "ud",
    "uds": "ud",
    "unidad": "ud",
    "unidades": "ud",
    "l": "l",
    "litro": "l",
    "litros": "l",
    "bolsa": "bolsa",
    "bolsas": "bolsa",
    "docena": "docena",
    "docenas": "docena",
    "lata": "lata",
    "latas": "lata",
    "pack": "pack",
    "packs": "pack",
    "paquete": "pack",
    "paquetes": "pack",
}


def unit_key(s: str) -> str:
    n = normalize(s)
    return UNIT_ALIASES.get(n, n)


class Product(Strict):
    sku: str
    name: str
    unit: str
    aliases: list[str]


class Catalog:
    def __init__(
        self, products: list[Product], review_limits: dict | None = None
    ) -> None:
        self.products = {p.sku: p for p in products}
        self.aliases = {
            p.sku: tuple(normalize(a) for a in [p.name, *p.aliases] if normalize(a))
            for p in products
        }
        if not products or len(self.products) != len(products):
            raise ValueError("Empty catalog or duplicated SKU")
        for p in products:
            if not p.sku.strip() or not normalize(p.name) or not unit_key(p.unit):
                raise ValueError("Empty SKU, product or unit")

        self.review_limits = parse_review_limits(
            {} if review_limits is None else review_limits, set(self.products)
        )

    def match(self, mention: str) -> tuple[Product | None, str]:
        if mention in self.products:
            return self.products[mention], ""
        query = normalize(mention)
        if not query:
            return None, "Producto vacío"
        scores = sorted(
            (
                (max(fuzz.ratio(query, a) for a in self.aliases[p.sku]), p.sku)
                for p in self.products.values()
            ),
            reverse=True,
        )
        best, sku = scores[0]
        second = scores[1][0] if len(scores) > 1 else 0
        # Conservative: only exact unambiguous matches are eligible for automatic acceptance.
        if best == 100 and second < 100:
            return self.products[sku], ""
        candidates = ", ".join(f"{s} ({v:.0f})" for v, s in scores[:3])
        if best >= 85 and best - second >= 8:
            return self.products[
                sku
            ], f"Coincidencia aproximada: {mention} → {sku}; {candidates}"
        return None, f"Producto ambiguo/desconocido: {mention}; {candidates}"

    def context(self, text: str, current: Order | None, limit: int = 25) -> list[dict]:
        words = normalize(text).split()
        chunks = [
            " ".join(words[i : i + n])
            for n in range(1, 5)
            for i in range(len(words) - n + 1)
        ]
        # Cap candidate work for very long text; backend rejects oversized batches.
        chunks = chunks[:1500] or [""]
        scored = []
        current_skus = {line.sku for line in current.lines} if current else set()
        for p in self.products.values():
            score = max(
                process.extractOne(a, chunks, scorer=fuzz.ratio)[1]
                for a in self.aliases[p.sku]
            )
            scored.append((101 if p.sku in current_skus else score, p.sku))
        return [
            self.products[s].model_dump()
            for _, s in sorted(scored, reverse=True)[:limit]
        ]


def quantity(value: str | None) -> Decimal:
    if value is None or not re.fullmatch(r"\d{1,7}(?:[.,]\d{1,3})?", value.strip()):
        raise ValueError("Cantidad ausente o formato no válido")
    try:
        q = Decimal(value.replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError("Cantidad no válida") from exc
    if not 0 < q <= 1000000:
        raise ValueError("Cantidad fuera de rango")
    return q


def canonical_qty(q: Decimal) -> str:
    return format(q.normalize(), "f")


def check_order(order: Order, catalog: Catalog) -> Order:
    if order.delivery_date is not None:
        if date.fromisoformat(order.delivery_date).isoformat() != order.delivery_date:
            raise ValueError("Fecha ISO no válida")
    seen = set()
    lines = []
    for line in order.lines:
        p = catalog.products.get(line.sku)
        if not p or line.sku in seen or unit_key(p.unit) != unit_key(line.unit):
            raise ValueError(f"SKU, unidad o duplicado no válido: {line.sku}")
        seen.add(line.sku)
        lines.append(
            Line(
                sku=p.sku, quantity=canonical_qty(quantity(line.quantity)), unit=p.unit
            )
        )
    return Order(lines=lines, delivery_date=order.delivery_date)


def quantity_supported(op: Operation) -> bool:
    """Conservative numeric evidence check, not a semantic proof of the order."""
    if op.quantity is None or op.unit is None:
        return False
    evidence = Masking().mask(op.evidence)
    # Remove opaque placeholders before looking for numbers. Require an explicit
    # amount followed by a recognized unit; ambiguous amounts require review.
    evidence = re.sub(r"\[PII_[A-Z]+_[a-f0-9]{32}\]", " ", evidence)
    matches = re.finditer(r"(?<![\w.,])([0-9]+(?:[.,][0-9]+)?)\s*([^\W\d_]+)", evidence)
    amounts = set()
    for match in matches:
        value, unit = match.groups()
        if unit_key(unit) != unit_key(op.unit):
            continue
        # A separated sign is still a sign; ISO dates elsewhere are harmless.
        if re.search(r"(?:[+\-−]|[0-9]\s*[/⁄:])\s*$", evidence[: match.start()]):
            return False
        # Three trailing digits may be a thousands separator in Spanish.
        if re.fullmatch(r"[1-9][0-9]*[.,][0-9]{3}", value):
            return False
        try:
            amounts.add(quantity(value))
        except ValueError:
            return False
    return amounts == {quantity(op.quantity)}


def propose(
    result: Extraction,
    current: Order | None,
    source: str,
    catalog: Catalog,
    *,
    ambiguous_as_new: bool = False,
) -> tuple[Order | None, list[str]]:
    issues = list(result.ambiguities) + instruction_issues(source)
    issues.extend(semantic_review_issues(result, current, source))

    def find_spans(quote: str, haystack: str) -> list[tuple[int, int]]:
        if not quote:
            return []
        # A literal substring is insufficient: "3 kg" also occurs in "13 kg".
        left = (
            r"(?<![\w.,+\-−])"
            if quote[0].isdigit()
            else (r"(?<!\w)" if quote[0].isalnum() else "")
        )
        right = r"(?!\w)" if quote[-1].isalnum() else ""
        spans = []
        for match in re.finditer(left + re.escape(quote) + right, haystack):
            if quote[0].isdigit() and re.search(
                r"(?:[+\-−]|[0-9]\s*[/⁄:])\s*$", haystack[: match.start()]
            ):
                continue
            spans.append(match.span())
        return spans

    def grounded_spans(
        evidence: str, *, allow_intent_formatting: bool = False
    ) -> list[tuple[int, int]]:
        quote = evidence.strip().casefold()
        haystack = source.casefold()
        spans = find_spans(quote, haystack)
        if spans or not allow_intent_formatting:
            return spans

        quote = re.sub(r"[ \t\r\n]+", " ", quote)
        normalized_source = re.sub(r"[ \t\r\n]+", " ", haystack)
        if (
            quote.startswith("«")
            and quote.endswith("»")
            and quote.count("«") == 1
            and quote.count("»") == 1
        ):
            quote = quote[1:-1].strip()
        return find_spans(quote, normalized_source)

    if not grounded_spans(result.evidence, allow_intent_formatting=True):
        issues.append("Falta evidencia textual de la intención")
    if result.intent == "non_order":
        if result.operations or result.delivery_date:
            issues.append("No pedido con datos de pedido")
        return None, issues
    ambiguous = result.intent == "ambiguous"
    intent = result.intent
    if ambiguous:
        issues.append("Intención ambigua")
        if not result.operations:
            return None, issues
        # These are conditional drafts, never automatically accepted orders.
        intent = "new" if ambiguous_as_new or not current else "modify"
    if intent == "cancel":
        if not current or result.operations or result.delivery_date:
            return None, issues + ["Cancelación sin pedido inequívoco"]
        return Order(lines=[], delivery_date=current.delivery_date), issues + [
            "Confirmar cancelación completa"
        ]
    if intent == "modify" and not current:
        issues.append("Modificación sin pedido abierto")
    if intent == "new" and current and not ambiguous:
        issues.append("Nuevo pedido con otro abierto; comprobar alcance")
    if not result.operations and not result.delivery_date:
        issues.append("Sin operaciones ni fecha")
    lines = (
        {line.sku: line for line in current.lines}
        if current and intent != "new"
        else {}
    )
    seen_evidence: set[tuple[str, str]] = set()
    used_spans: dict[str, list[tuple[int, int]]] = {}
    accepted_operations = 0
    for op in result.operations:
        spans = grounded_spans(op.evidence)
        if not spans:
            issues.append("Operación sin evidencia textual")
            if ambiguous:
                continue
        mention = normalize(op.product)
        normalized_operation_evidence = normalize(op.evidence)
        evidence_products = {
            product.sku
            for product in catalog.products.values()
            for alias in [product.name, *product.aliases]
            if normalize(alias)
            and f" {normalize(alias)} " in f" {normalized_operation_evidence} "
        }
        contextual_sku = catalog.products.get(op.product)
        contextual_operation_valid = op.action == "remove" and op.quantity is None
        if op.action != "remove":
            try:
                contextual_operation_valid = quantity_supported(op) and bool(
                    op.unit
                    and contextual_sku
                    and unit_key(op.unit) == unit_key(contextual_sku.unit)
                )
            except ValueError:
                contextual_operation_valid = False
        contextual_sku_allowed = bool(
            contextual_sku
            and result.intent == "modify"
            and current
            and any(line.sku == contextual_sku.sku for line in current.lines)
            and spans
            and evidence_products.issubset({contextual_sku.sku})
            and contextual_operation_valid
        )
        product_mentioned = bool(
            mention and f" {mention} " in f" {normalize(op.evidence)} "
        )
        if not product_mentioned and not contextual_sku_allowed:
            issues.append(
                "Producto no explícito en la evidencia; comprobar referencia contextual"
            )
            if ambiguous:
                continue
        if contextual_sku_allowed:
            p, issue = contextual_sku, ""
        else:
            p, issue = catalog.match(op.product)
        if issue:
            issues.append(issue)
        if p is None:
            continue
        evidence_key = (p.sku, op.evidence.strip().casefold())
        previous_spans = used_spans.setdefault(p.sku, [])
        overlap = spans and all(
            any(
                start < old_end and old_start < end
                for old_start, old_end in previous_spans
            )
            for start, end in spans
        )
        if evidence_key in seen_evidence or overlap:
            issues.append(f"Evidencia reutilizada para el mismo producto: {p.sku}")
            if ambiguous:
                continue
        seen_evidence.add(evidence_key)
        previous_spans.extend(spans)
        prev = lines.get(p.sku)
        if op.action in {"remove", "subtract", "set"} and not prev:
            issues.append(f"Operación {op.action} sin línea existente: {p.sku}")
            continue
        if op.action == "remove":
            if op.quantity is not None:
                issues.append("Eliminación total con cantidad")
                continue
            lines.pop(p.sku, None)
            accepted_operations += 1
            continue
        try:
            q = quantity(op.quantity)
            if op.unit is None or unit_key(op.unit) != unit_key(p.unit):
                raise ValueError(f"Unidad ausente o incompatible: {p.sku}")
            if not quantity_supported(op):
                issues.append(
                    f"Cantidad/unidad sin evidencia numérica inequívoca: {p.sku}"
                )
                if ambiguous:
                    continue
            if op.action == "add" and prev:
                q += quantity(prev.quantity)
            elif op.action == "subtract" and prev:
                q = quantity(prev.quantity) - q
            if q < 0 or q > 1000000:
                raise ValueError("Cantidad resultante fuera de rango")
            if q == 0:
                lines.pop(p.sku, None)
            else:
                lines[p.sku] = Line(sku=p.sku, quantity=canonical_qty(q), unit=p.unit)
            accepted_operations += 1
        except ValueError as exc:
            issues.append(str(exc))
    if result.delivery_date and result.delivery_date != (
        current.delivery_date if current and intent != "new" else None
    ):
        if not re.search(
            r"(?<!\d)" + re.escape(result.delivery_date) + r"(?!\d)", source
        ):
            issues.append(
                "Fecha nueva sin evidencia ISO explícita; comprobar fecha relativa o interpretada"
            )
    delivery = result.delivery_date or (
        current.delivery_date if current and intent != "new" else None
    )
    order = Order(lines=list(lines.values()), delivery_date=delivery)
    try:
        order = check_order(order, catalog)
    except ValueError as exc:
        issues.append(str(exc))
        return None, issues
    if not order.lines:
        issues.append("Pedido vacío; confirmar cancelación")
    if ambiguous and (not accepted_operations or not order.lines):
        return None, issues
    issues.extend(quantity_review_issues(order, current, catalog.review_limits))
    return order, issues
