"""Offline evaluation diagnostics, including failure and privacy boundaries."""

import json
from pathlib import Path

import httpx
import pytest

from app.domain import Extraction, Operation
from app.excel import read_catalog, read_mapping
from app.settings import Settings
from scripts import evaluate
from scripts.demo import create_examples
from scripts.evaluation_report import issue_codes, summarize


def test_issue_codes_never_keep_free_text() -> None:
    issues = ["sensitive@example.com", "Unidad ausente o incompatible: P002", "secret"]
    assert issue_codes(issues, 1) == [
        "incompatible_unit",
        "model_ambiguity",
        "other_validation",
    ]


def test_detailed_report_and_legacy_metrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    create_examples(tmp_path)
    settings = Settings(data=tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "mock")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    source = "Ponme 2 kg de patatas"
    order = {
        "lines": [{"sku": "P002", "quantity": "2", "unit": "kg"}],
        "delivery_date": None,
    }
    path = tmp_path / "cases.jsonl"
    cases = [
        ("new", "new", order, False),
        ("non_order", "non_order", None, True),
        ("ambiguous", "ambiguous", None, True),
        ("failure", "new", order, True),
    ]
    with path.open("w", encoding="utf-8") as stream:
        for category, intent, expected, review in cases:
            stream.write(
                json.dumps(
                    {
                        "case_id": category,
                        "category": category,
                        "messages": [
                            {"date": "2026-11-28T10:00:00+01:00", "text": source}
                        ],
                        "current": None,
                        "expected_intent": intent,
                        "expected_order": expected,
                        "expected_review": review,
                    }
                )
                + "\n"
            )
    calls = []

    def fake_extract(*args: object, **kwargs: object) -> tuple[Extraction, dict]:
        calls.append(1)
        if len(calls) == 4:
            raise RuntimeError("do not record this sensitive error")
        return Extraction(
            intent="new",
            operations=[
                Operation(
                    action="add",
                    product="patatas",
                    quantity="2",
                    unit="kg",
                    evidence=source,
                )
            ],
            delivery_date=None,
            ambiguities=["sensitive@example.com"] if len(calls) == 3 else [],
            evidence=source,
        ), {"input_tokens": 10, "output_tokens": 5}

    monkeypatch.setattr(evaluate, "extract", fake_extract)
    report = tmp_path / "report"
    monkeypatch.setattr(
        "sys.argv",
        ["evaluate", str(path), "--allow-paid-api", "--report-dir", str(report)],
    )
    evaluate.main()
    summary = json.loads(capsys.readouterr().out)
    assert summary == json.loads((report / "summary.json").read_text(encoding="utf-8"))
    body = (report / "cases.jsonl").read_text(encoding="utf-8")
    assert source not in body
    assert "sensitive" not in body
    rows = [json.loads(line) for line in body.splitlines()]
    assert len(rows) == len(calls) == 4
    assert rows[0]["exact"] and not rows[0]["review"]
    assert rows[1]["proposed_order"] == order
    assert rows[2]["issue_codes"] == ["model_ambiguity"]
    assert rows[3]["error"] == "inference" and rows[3]["review"]
    assert summary["exact"] == 1
    assert summary["errors"] == 1
    assert summary["review"] == 2
    assert summary["false_order_intents"] == 2
    assert summary["false_non_order_detections"] == summary["ambiguous_as_order"] == 1
    assert summary["unsafe_without_review"] == summary["missed_required_reviews"] == 1
    assert summary["intent_confusion"]["new"] == {"new": 1, "error": 1}
    assert sum(v["cases"] for v in summary["by_category"].values()) == 4
    assert summary["input_tokens"] == 30 and summary["output_tokens"] == 15
    assert summarize(rows)["exact"] == 1
    with pytest.raises(FileExistsError):
        evaluate.main()
    assert len(calls) == 4
    catalog = read_catalog(tmp_path / "catalog.xlsx", read_mapping(settings.config))
    path.write_text(path.read_text(encoding="utf-8") * 2, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate case ID"):
        evaluate.prepare_cases(path, settings, catalog)


def test_report_requires_paid_consent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(evaluate, "extract", lambda *args: pytest.fail("paid call"))
    report = tmp_path / "report"
    monkeypatch.setattr(
        "sys.argv", ["evaluate", "missing.jsonl", "--report-dir", str(report)]
    )
    with pytest.raises(SystemExit):
        evaluate.main()
    assert not report.exists()


def test_validation_failure_is_not_counted_as_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    create_examples(tmp_path)
    settings = Settings(data=tmp_path)
    catalog = read_catalog(tmp_path / "catalog.xlsx", read_mapping(settings.config))
    case = {
        "case_id": "failure",
        "category": "non_order",
        "line": 1,
        "messages": [],
        "source": "",
        "current": None,
        "expected_intent": "non_order",
        "expected_order": None,
        "expected_review": False,
    }
    result = Extraction(
        intent="non_order",
        operations=[],
        delivery_date=None,
        ambiguities=[],
        evidence="",
    )
    monkeypatch.setattr(evaluate, "extract", lambda *args: (result, {}))

    def fail(*args: object) -> None:
        raise ValueError("private error")

    monkeypatch.setattr(evaluate, "propose", fail)
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: pytest.fail("paid"))
    ) as c:
        row = evaluate.evaluate_case(case, c, settings, "mock", catalog)
    assert row["error"] == "validation" and row["review"] and not row["exact"]
    assert summarize([row])["intent_confusion"] == {"non_order": {"error": 1}}


def test_copilot_evaluation_requires_review_even_for_exact_non_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    create_examples(tmp_path)
    settings = Settings(data=tmp_path, ai_provider="copilot_studio_gateway")
    catalog = read_catalog(tmp_path / "catalog.xlsx", read_mapping(settings.config))
    case = {
        "case_id": "copilot-review",
        "category": "non_order",
        "line": 1,
        "messages": [{"text": "Gracias", "date": "2026-12-10T12:00:00+01:00"}],
        "source": "Gracias",
        "current": None,
        "expected_intent": "non_order",
        "expected_order": None,
        "expected_review": True,
    }
    result = Extraction(
        intent="non_order",
        operations=[],
        delivery_date=None,
        ambiguities=[],
        evidence="Gracias",
    )
    monkeypatch.setattr(evaluate, "extract", lambda *args: (result, {}))
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: pytest.fail("paid"))
    ) as client:
        row = evaluate.evaluate_case(case, client, settings, "copilot-studio", catalog)
    assert row["exact"] and row["review"]
    assert row["issue_codes"] == ["mandatory_provider_review"]
    assert summarize([row])["missed_required_reviews"] == 0
