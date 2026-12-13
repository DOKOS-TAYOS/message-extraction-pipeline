"""Aggregate diagnostics without storing raw messages, evidence or error bodies."""

from collections import Counter
from math import ceil

from app.observability import ISSUE_PREFIXES as ISSUE_PREFIXES
from app.observability import issue_codes as issue_codes

ORDER_INTENTS = {"new", "modify", "cancel"}
INTENTS = ORDER_INTENTS | {"non_order", "ambiguous"}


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
