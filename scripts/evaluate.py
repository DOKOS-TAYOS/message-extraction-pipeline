"""Evaluate one model on labeled, de-identified JSONL cases.

The command makes paid API calls. Cases must contain no personal data.
"""

import argparse
import hashlib
import json
import time
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

import httpx

from app.domain import Catalog, Order, check_order
from app.excel import read_catalog, read_mapping
from app.llm import extract, prompt_version
from app.observability import failure_code
from app.order_task import validate_result as propose
from app.settings import Settings
from scripts.evaluation_report import INTENTS, issue_codes, summarize


def canonical(order: Order | None) -> tuple | None:
    if order is None:
        return None
    return (
        order.delivery_date,
        tuple(sorted((line.sku, line.quantity, line.unit) for line in order.lines)),
    )


def prepare_cases(path: Path, settings: Settings, catalog: Catalog) -> list[dict]:
    cases = []
    seen = set()
    for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        case = json.loads(line)
        case_id = case.get("case_id", f"line-{index}")
        category = case.get("category", "uncategorized")
        if not isinstance(case_id, str) or not case_id or case_id in seen:
            raise ValueError("Invalid or duplicate case ID")
        if not isinstance(category, str) or not category:
            raise ValueError("Invalid category")
        seen.add(case_id)
        messages = case["messages"]
        if not messages or len(messages) > settings.max_messages:
            raise ValueError("Invalid evaluation batch size")
        for message in messages:
            if datetime.fromisoformat(message["date"]).utcoffset() is None:
                raise ValueError("Message dates must include a timezone")
        source = "\n".join(m["text"] for m in messages)
        if len(source) > settings.max_chars:
            raise ValueError("Evaluation batch too long")
        expected_intent = case["expected_intent"]
        if expected_intent not in INTENTS:
            raise ValueError("Unknown expected intent")
        must_review = case.get("expected_review", False)
        if not isinstance(must_review, bool):
            raise ValueError("expected_review must be a boolean")
        for key in ("current", "expected_order"):
            case[key] = (
                check_order(Order.model_validate(case[key]), catalog)
                if case.get(key) is not None
                else None
            )
        cases.append(
            {
                **case,
                "case_id": case_id,
                "category": category,
                "line": index,
                "source": source,
                "expected_review": must_review,
            }
        )
    return cases


def evaluate_case(
    case: dict,
    client: httpx.Client,
    settings: Settings,
    model: str,
    catalog: Catalog,
    *,
    capture_extraction: bool = False,
) -> dict:
    expected = case["expected_order"]
    row = dict(
        case_id=case["case_id"],
        category=case["category"],
        line=case["line"],
        expected_intent=case["expected_intent"],
        expected_order=expected.model_dump() if expected is not None else None,
        expected_review=case["expected_review"],
        actual_intent=None,
        proposed_order=None,
        intent_exact=False,
        order_exact=False,
        exact=False,
        review=True,
        issue_codes=[],
        error=None,
        input_tokens=0,
        output_tokens=0,
    )
    start = time.monotonic()
    stage = "inference"

    def observe(phase: str, data: dict) -> None:
        # Keep only phase names emitted by the existing local pipeline.
        row["last_phase"] = phase

    if capture_extraction:
        row.update(extraction=None, last_phase=None)
    try:
        result, usage = extract(
            client,
            settings,
            model,
            case["messages"],
            case["current"],
            catalog,
            **({"observer": observe} if capture_extraction else {}),
        )
        row["actual_intent"] = result.intent
        if capture_extraction:
            row["extraction"] = result.model_dump()
            row["last_phase"] = "validation_started"
        stage = "validation"
        proposed, issues = propose(
            result, case["current"], case["source"], catalog, messages=case["messages"]
        )
        if capture_extraction:
            row["last_phase"] = "validation_finished"
        intent_exact = result.intent == case["expected_intent"]
        order_exact = canonical(proposed) == canonical(expected)
        review = bool(issues) or (proposed is None and result.intent != "non_order")
        codes = issue_codes(issues, len(result.ambiguities))
        if review and not codes:
            codes = ["missing_proposal"]
        if settings.ai_provider == "copilot_studio_gateway":
            review = True
            codes = sorted([*codes, "mandatory_provider_review"])
        row.update(
            proposed_order=proposed.model_dump() if proposed is not None else None,
            intent_exact=intent_exact,
            order_exact=order_exact,
            exact=intent_exact and order_exact,
            review=review,
            issue_codes=codes,
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
        )
    except Exception as exc:
        # Error bodies can contain provider credentials or message content.
        row["error"] = stage
        row["failure_code"] = failure_code(exc)
        row["issue_codes"] = ["processing_error"]
    row["seconds"] = round(time.monotonic() - start, 4)
    return row


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_capture(cases: Path, report_dir: Path | None, settings: Settings) -> None:
    """Restrict full extraction capture to the frozen local synthetic benchmark."""
    root = Path(__file__).resolve().parents[1]
    benchmark = root / "benchmarks" / "orders"
    private_root = (root / "data" / "order-benchmark").resolve()
    if (
        settings.ai_provider != "llama_cpp"
        or report_dir is None
        or not report_dir.resolve().is_relative_to(private_root)
        or not settings.data.resolve().is_relative_to(private_root)
        or cases.resolve().parent != (benchmark / "fixtures").resolve()
    ):
        raise ValueError(
            "Extraction capture requires the private local synthetic benchmark"
        )
    manifest = json.loads(
        (benchmark / "dataset-hashes.json").read_text(encoding="utf-8")
    )
    if manifest.get(cases.name) != sha256(cases):
        raise ValueError("Extraction capture requires a frozen synthetic fixture")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--allow-paid-api", action="store_true")
    parser.add_argument("--report-dir", type=Path)
    parser.add_argument("--category", action="append")
    parser.add_argument("--capture-synthetic-extractions", action="store_true")
    args = parser.parse_args()
    settings = Settings.from_env()
    if not args.allow_paid_api:
        parser.error("Explicit --allow-paid-api required")
    if args.capture_synthetic_extractions:
        validate_capture(args.cases, args.report_dir, settings)
    catalog_path = settings.data / "catalog.xlsx"
    catalog = read_catalog(catalog_path, read_mapping(settings.config))
    cases = prepare_cases(args.cases, settings, catalog)
    if args.category:
        unknown = set(args.category) - {case["category"] for case in cases}
        if unknown:
            parser.error("Unknown evaluation category")
        cases = [case for case in cases if case["category"] in args.category]
    if not cases:
        parser.error("Empty evaluation set")
    settings.validate_provider()
    model = args.model or settings.model
    metadata = dict(
        model=model,
        provider=settings.ai_provider,
        prompt_version=prompt_version(settings),
        dataset_sha256=sha256(args.cases),
        catalog_sha256=sha256(catalog_path),
        mapping_sha256=sha256(settings.config),
        selected_categories=args.category,
        planned_cases=len(cases),
        capture_synthetic_extractions=args.capture_synthetic_extractions,
    )
    report_dir = args.report_dir
    if report_dir is not None:
        report_dir.mkdir(parents=True, exist_ok=False)
        (report_dir / "metadata.json").write_text(
            json.dumps(metadata, indent=2), encoding="utf-8"
        )
    rows = []
    start = time.monotonic()
    report = (
        (report_dir / "cases.jsonl").open("x", encoding="utf-8")
        if report_dir is not None
        else nullcontext()
    )
    with (
        report as stream,
        httpx.Client(
            timeout=httpx.Timeout(settings.ai_timeout_seconds, connect=10),
            follow_redirects=False,
            trust_env=settings.ai_provider
            not in {"llama_cpp", "copilot_studio_gateway"},
        ) as client,
    ):
        for case in cases:
            row = evaluate_case(
                case,
                client,
                settings,
                model,
                catalog,
                capture_extraction=args.capture_synthetic_extractions,
            )
            rows.append(row)
            if stream is not None:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                stream.flush()
    summary = {**metadata, **summarize(rows)}
    summary["seconds"] = round(time.monotonic() - start, 2)
    output = json.dumps(summary, indent=2, ensure_ascii=False)
    if report_dir is not None:
        (report_dir / "summary.json").write_text(output + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
