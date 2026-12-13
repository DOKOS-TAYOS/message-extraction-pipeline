"""Offline checks for diagnostic classification and synthetic trace privacy."""

import json
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel

from app.domain import Extraction, Operation
from app.excel import read_catalog, read_mapping
from app.observability import ModelResponseError, failure_code, issue_codes
from app.providers import StructuredRequest, _parse_chat_response
from app.settings import Settings
from benchmarks.orders.case_diagnostics import safe_extraction_trace
from scripts import evaluate
from scripts.demo import create_examples


class Output(BaseModel):
    value: str


@pytest.mark.parametrize(
    ("reason", "refusal", "expected"),
    [
        ("length", None, "output_limit"),
        ("stop", "private refusal", "response_refused"),
        ("unknown-private-reason", None, "response_incomplete"),
    ],
)
def test_incomplete_response_codes(
    reason: str, refusal: str | None, expected: str
) -> None:
    response = httpx.Response(
        200,
        request=httpx.Request("POST", "http://127.0.0.1:8080"),
        json={"choices": [{"finish_reason": reason, "message": {"refusal": refusal}}]},
    )
    with pytest.raises(ModelResponseError) as caught:
        _parse_chat_response(response, StructuredRequest("test", {}, Output, "output"))
    assert failure_code(caught.value) == expected
    assert "private" not in str(caught.value)


def test_output_limit_without_message() -> None:
    response = httpx.Response(
        200,
        request=httpx.Request("POST", "http://127.0.0.1:8080"),
        json={"choices": [{"finish_reason": "length"}]},
    )
    with pytest.raises(ModelResponseError) as caught:
        _parse_chat_response(response, StructuredRequest("test", {}, Output, "output"))
    assert failure_code(caught.value) == "output_limit"


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ("not JSON, private", "response_json_invalid"),
        ('{"value":123}', "schema_invalid"),
    ],
)
def test_structured_response_failure_codes(body: str, code: str) -> None:
    with pytest.raises(ValueError) as caught:
        Output.model_validate_json(body)
    assert failure_code(caught.value) == code


def test_private_trace_is_opt_in_and_public_trace_is_safe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_examples(tmp_path)
    settings = Settings(data=tmp_path)
    catalog = read_catalog(tmp_path / "catalog.xlsx", read_mapping(settings.config))
    source = "Ponme 2 kg de patata. Correo: private@example.invalid"
    case = {
        "case_id": "synthetic-001",
        "category": "new",
        "line": 1,
        "messages": [{"text": source, "date": "2026-12-10T10:00:00+01:00"}],
        "source": source,
        "current": None,
        "expected_intent": "new",
        "expected_order": None,
        "expected_review": True,
    }
    result = Extraction(
        intent="new",
        delivery_date=None,
        evidence=source,
        ambiguities=["private"],
        operations=[
            Operation(
                action="add",
                product="patata",
                quantity="2",
                unit="kg",
                evidence="2 kg de patata",
            )
        ],
    )

    def fake_extract(*args: object, **kwargs: object) -> tuple[Extraction, dict]:
        observer = kwargs.get("observer")
        if observer:
            observer("locally_processed", {"private": source})
        return result, {"input_tokens": 10, "output_tokens": 5}

    monkeypatch.setattr(evaluate, "extract", fake_extract)
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: pytest.fail("network"))
    ) as c:
        standard = evaluate.evaluate_case(case, c, settings, "mock", catalog)
        captured = evaluate.evaluate_case(
            case,
            c,
            settings,
            "mock",
            catalog,
            capture_extraction=True,
        )
    assert "extraction" not in standard
    assert "private" not in json.dumps(standard)
    assert captured["extraction"] == result.model_dump()
    assert captured["last_phase"] == "validation_finished"
    replay, issues = evaluate.propose(
        Extraction.model_validate(captured["extraction"]),
        case["current"],
        source,
        catalog,
    )
    assert replay is not None
    assert replay.model_dump() == captured["proposed_order"]
    assert issue_codes(issues, len(result.ambiguities)) == captured["issue_codes"]
    public = safe_extraction_trace(captured)
    assert public["operation_actions"] == ["add"]
    assert public["model_ambiguities"] == 1
    assert not public["extracted_date_present"]
    assert "private" not in json.dumps(public)
    assert "patata" not in json.dumps(public)

    captured["last_phase"] = "private phase"
    captured["failure_code"] = "private error"
    captured["error"] = "inference"
    assert safe_extraction_trace(captured)["failure_code"] == "processing_error"
    assert safe_extraction_trace(captured)["last_phase"] is None


def test_capture_rejects_non_benchmark_inputs(tmp_path: Path) -> None:
    settings = Settings(data=tmp_path, ai_provider="llama_cpp")
    with pytest.raises(ValueError, match="private local synthetic"):
        evaluate.validate_capture(tmp_path / "cases.jsonl", tmp_path, settings)
