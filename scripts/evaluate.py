"""Evaluate one configured model on labeled, de-identified JSONL cases.

The command makes paid API calls. Cases must contain no personal data.
"""

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import httpx

from app.domain import Order, check_order, propose
from app.excel import read_catalog, read_mapping
from app.llm import extract
from app.settings import Settings


def canonical(order: Order | None) -> tuple | None:
    if order is None:
        return None
    return (
        order.delivery_date,
        tuple(sorted((line.sku, line.quantity, line.unit) for line in order.lines)),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--allow-paid-api", action="store_true")
    args = parser.parse_args()
    settings = Settings.from_env()
    if not args.allow_paid_api:
        parser.error("Explicit --allow-paid-api required")
    catalog = read_catalog(
        settings.data / "catalog.xlsx", read_mapping(settings.config)
    )
    cases = [
        json.loads(line)
        for line in args.cases.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not cases:
        parser.error("Empty evaluation set")
    settings.validate_provider()
    model = args.model or settings.model
    metrics = dict(
        cases=len(cases),
        errors=0,
        order_cases=0,
        detected_order_cases=0,
        false_order_intents=0,
        exact=0,
        review=0,
        unsafe_without_review=0,
        required_review_cases=0,
        missed_required_reviews=0,
        input_tokens=0,
        output_tokens=0,
    )
    start = time.monotonic()
    with httpx.Client(
        timeout=httpx.Timeout(35, connect=10), follow_redirects=False
    ) as client:
        for case in cases:
            messages = case["messages"]
            if not messages or len(messages) > settings.max_messages:
                raise ValueError("Invalid evaluation batch size")
            for message in messages:
                if datetime.fromisoformat(message["date"]).tzinfo is None:
                    raise ValueError("Message dates must include a timezone")
            source = "\n".join(m["text"] for m in messages)
            if len(source) > settings.max_chars:
                raise ValueError("Evaluation batch too long")
            base = (
                check_order(Order.model_validate(case["current"]), catalog)
                if case.get("current") is not None
                else None
            )
            expected = (
                check_order(Order.model_validate(case["expected_order"]), catalog)
                if case.get("expected_order") is not None
                else None
            )
            expected_intent = case["expected_intent"]
            must_review = case.get("expected_review", False)
            if not isinstance(must_review, bool):
                raise ValueError("expected_review must be a boolean")
            metrics["required_review_cases"] += int(must_review)
            order_case = expected_intent in {"new", "modify", "cancel"}
            metrics["order_cases"] += int(order_case)
            try:
                result, usage = extract(
                    client, settings, model, messages, base, catalog
                )
                proposed, issues = propose(result, base, source, catalog)
            except Exception:
                metrics["errors"] += 1
                metrics["review"] += 1
                continue
            detected = result.intent in {"new", "modify", "cancel"}
            metrics["detected_order_cases"] += int(order_case and detected)
            metrics["false_order_intents"] += int(not order_case and detected)
            exact = result.intent == expected_intent and canonical(
                proposed
            ) == canonical(expected)
            metrics["exact"] += int(exact)
            requires_review = bool(issues) or (
                proposed is None and result.intent != "non_order"
            )
            metrics["review"] += int(requires_review)
            metrics["missed_required_reviews"] += int(
                must_review and not requires_review
            )
            metrics["unsafe_without_review"] += int(not requires_review and not exact)
            for key in ("input_tokens", "output_tokens"):
                metrics[key] += int(usage.get(key, 0))
    metrics["seconds"] = round(time.monotonic() - start, 2)
    print(json.dumps({"model": model, **metrics}, indent=2))


if __name__ == "__main__":
    main()
