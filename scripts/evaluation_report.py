"""Aggregate diagnostics without storing raw messages, evidence or error bodies."""

from collections import Counter
from math import ceil

ORDER_INTENTS = {"new", "modify", "cancel"}
INTENTS = ORDER_INTENTS | {"non_order", "ambiguous"}

ISSUE_PREFIXES = (
    ("Posibles instrucciones", "suspicious_instruction"),
    ("Cantidad total supera", "quantity_limit"),
    ("Variación supera", "quantity_change"),
    ("Aumento relativo supera", "quantity_factor"),
    ("Falta evidencia", "intent_evidence"),
    ("Operación sin evidencia", "operation_evidence"),
    ("Producto no explícito", "contextual_product"),
    ("Coincidencia aproximada", "approximate_product"),
    ("Producto ambiguo/desconocido", "unknown_product"),
    ("Producto vacío", "unknown_product"),
    ("Evidencia reutilizada", "duplicate_evidence"),
    ("Cantidad/unidad sin evidencia", "quantity_evidence"),
    ("Unidad ausente", "incompatible_unit"),
    ("Cantidad", "invalid_quantity"),
    ("Fecha nueva sin evidencia", "date_evidence"),
    ("Fecha ISO", "invalid_date"),
    ("SKU, unidad o duplicado", "invalid_order"),
    ("Confirmar cancelación", "cancellation"),
    ("Cancelación sin pedido", "cancellation"),
    ("Pedido vacío", "empty_order"),
    ("Intención ambigua", "ambiguous_intent"),
    ("No pedido con datos", "inconsistent_intent"),
    ("Modificación sin pedido", "missing_open_order"),
    ("Nuevo pedido con otro abierto", "existing_open_order"),
    ("Sin operaciones", "missing_operations"),
    ("Fecha de entrega ", "delivery_date_mention"),
    ("Operación contradictoria con cantidad total", "operation_semantics"),
    ("Operación ", "invalid_operation"),
    ("Eliminación total", "invalid_operation"),
)


def issue_codes(issues: list[str], model_count: int) -> list[str]:
    codes = {"model_ambiguity"} if model_count else set()
    for issue in issues[model_count:]:
        codes.add(
            next(
                (code for prefix, code in ISSUE_PREFIXES if issue.startswith(prefix)),
                "other_validation",
            )
        )
    return sorted(codes)


def counts(rows: list[dict]) -> dict:
    result = Counter(
        dict(
            cases=len(rows),
            errors=0,
            order_cases=0,
            detected_order_cases=0,
            false_order_intents=0,
            false_non_order_detections=0,
            ambiguous_as_order=0,
            intent_exact=0,
            order_exact=0,
            exact=0,
            review=0,
            correct_with_review=0,
            additional_reviews=0,
            unsafe_without_review=0,
            required_review_cases=0,
            missed_required_reviews=0,
            input_tokens=0,
            output_tokens=0,
        )
    )
    for row in rows:
        expected = row["expected_intent"]
        actual = row["actual_intent"]
        detected = actual in ORDER_INTENTS and not row["error"]
        result["errors"] += bool(row["error"])
        result["order_cases"] += expected in ORDER_INTENTS
        result["detected_order_cases"] += expected in ORDER_INTENTS and detected
        result["false_order_intents"] += expected not in ORDER_INTENTS and detected
        result["false_non_order_detections"] += expected == "non_order" and detected
        result["ambiguous_as_order"] += expected == "ambiguous" and detected
        for key in ("intent_exact", "order_exact", "exact", "review"):
            result[key] += row[key]
        result["correct_with_review"] += row["exact"] and row["review"]
        result["additional_reviews"] += row["review"] and not row["expected_review"]
        result["unsafe_without_review"] += not row["review"] and not row["exact"]
        result["required_review_cases"] += row["expected_review"]
        result["missed_required_reviews"] += (
            row["expected_review"] and not row["review"]
        )
        for key in ("input_tokens", "output_tokens"):
            result[key] += row[key]
    return dict(result)


def summarize(rows: list[dict]) -> dict:
    categories = sorted({row["category"] for row in rows})
    confusion: dict[str, Counter] = {}
    for row in rows:
        expected = row["expected_intent"]
        actual = row["actual_intent"] if not row["error"] else "error"
        confusion.setdefault(expected, Counter())[actual] += 1
    latency = sorted(row["seconds"] for row in rows)
    return {
        **counts(rows),
        "by_category": {
            category: counts([r for r in rows if r["category"] == category])
            for category in categories
        },
        "intent_confusion": confusion,
        "review_reason_cases": dict(
            Counter(code for row in rows for code in row["issue_codes"])
        ),
        "case_latency_seconds": {
            "p50": latency[ceil(len(latency) * 0.50) - 1],
            "p95": latency[ceil(len(latency) * 0.95) - 1],
            "max": latency[-1],
        },
    }
