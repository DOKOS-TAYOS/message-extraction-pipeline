"""Offline regression and transport parity for the isolated report candidate."""

import json
from datetime import date
from unittest import TestCase

import httpx
from pydantic import BaseModel, ValidationError

from app.providers import LlamaCppProvider, OpenAIProvider, StructuredRequest
from app.report_reference_candidate import (
    ReportClassification,
    build_candidate_request,
    extract_candidate_report,
    restore_candidate,
)
from app.report_task import (
    ReportContext,
    ReportFact,
    build_report_request,
    validate_report,
)
from app.time_catalog import Issue, TimeCatalog

DAY = date(2026, 12, 13)
SENDER = "synthetic-operator"
ISSUE = "R-1"
CATALOG = TimeCatalog(
    users=frozenset({"u1"}),
    bindings=(("bridge", SENDER, "u1"),),
    projects=(("P1", "Synthetic project"),),
    epics=(),
    periods=(),
    issues=(Issue(ISSUE, "P1", "", "", "Synthetic issue", "", ()),),
    assignments=frozenset({("u1", ISSUE)}),
)


class FakeProvider:
    def __init__(self, output: dict) -> None:
        self.output = output
        self.calls = 0

    def generate(
        self, model: str, request: StructuredRequest
    ) -> tuple[BaseModel, dict]:
        self.calls += 1
        assert request.name == "work_report_reference"
        assert SENDER not in str(request.data)
        assert ISSUE not in str(request.data)
        assert "Synthetic issue" not in str(request.data)
        return request.schema.model_validate(self.output), {"output_tokens": 9}


def candidate_request(text: str) -> tuple[ReportContext, StructuredRequest]:
    return build_candidate_request(CATALOG, "bridge", SENDER, ISSUE, text, DAY)


class TestReportReferenceCandidate(TestCase):
    def test_exact_source_evidence_and_duplicate_lines(self) -> None:
        text = (
            f"  {SENDER} sustituyó la válvula\r\n\r\n"
            "No terminó la prueba\r\nNo terminó la prueba\r\nMedición: 2,1 mm"
        )
        provider = FakeProvider(
            {"kinds": ["activity", "status", "status", "measurement"], "conflicts": []}
        )
        context, result, usage = extract_candidate_report(
            provider, "mock", CATALOG, "bridge", SENDER, ISSUE, text, DAY
        )
        self.assertEqual(
            [fact.evidence for fact in result.facts],
            [
                f"  {SENDER} sustituyó la válvula",
                "No terminó la prueba",
                "No terminó la prueba",
                "Medición: 2,1 mm",
            ],
        )
        self.assertEqual([fact.line for fact in result.facts], [1, 2, 3, 4])
        self.assertEqual(validate_report(context, result, CATALOG), ())
        self.assertEqual(provider.calls, 1)
        self.assertEqual(usage, {"output_tokens": 9})

    def test_schema_has_exact_length_and_same_categories(self) -> None:
        _, request = candidate_request("Inspección realizada\nResultado: correcto")
        schema = request.schema.model_json_schema()
        kinds = schema["properties"]["kinds"]
        self.assertEqual(kinds["minItems"], 2)
        self.assertEqual(kinds["maxItems"], 2)
        self.assertEqual(
            kinds["items"]["enum"],
            ReportFact.model_json_schema()["properties"]["kind"]["enum"],
        )
        self.assertFalse(schema["additionalProperties"])
        for output in (
            {"kinds": ["activity"], "conflicts": []},
            {"kinds": ["activity", "status", "other"], "conflicts": []},
            {"kinds": ["activity", "bad"], "conflicts": []},
            {"kinds": ["activity", "status"], "conflicts": [], "evidence": "invented"},
        ):
            with self.subTest(output=output), self.assertRaises(ValidationError):
                request.schema.model_validate(output)

    def test_actual_conflict_references_only_block_affected_lines(self) -> None:
        context, request = candidate_request(
            "Se inspeccionó el equipo\nMedición: 2 mm\nMedición: 7 mm\nArchivo adjunto"
        )
        response = request.schema.model_validate(
            {
                "kinds": ["activity", "measurement", "measurement", "other"],
                "conflicts": [{"first_line": 2, "second_line": 3}],
            }
        )
        result = restore_candidate(context, response)
        self.assertEqual(
            [fact.kind for fact in result.facts],
            ["activity", "uncertain", "uncertain", "other"],
        )
        self.assertEqual(
            validate_report(context, result, CATALOG), ("uncertain_claim",)
        )
        self.assertEqual(result.facts[1].evidence, "Medición: 2 mm")
        self.assertEqual(response.model_dump()["kinds"][1], "measurement")

    def test_explicit_doubt_retains_original_reviewer_block(self) -> None:
        context, request = candidate_request(
            "Se inspeccionó el equipo\nNo se ha confirmado el resultado"
        )
        response = request.schema.model_validate(
            {"kinds": ["activity", "uncertain"], "conflicts": []}
        )
        result = restore_candidate(context, response)
        self.assertEqual(
            validate_report(context, result, CATALOG), ("uncertain_claim",)
        )

    def test_missing_activity_remains_blocked(self) -> None:
        context, request = candidate_request("Equipo parado\nArchivo adjunto")
        response = request.schema.model_validate(
            {"kinds": ["status", "other"], "conflicts": []}
        )
        result = restore_candidate(context, response)
        self.assertEqual(
            validate_report(context, result, CATALOG), ("missing_activity",)
        )

    def test_invalid_conflict_references_fail_closed(self) -> None:
        context, _ = candidate_request("Actividad\nMedición\nEstado")
        for pairs in (
            [(2, 2)],
            [(3, 1)],
            [(1, 4)],
            [(1, 2), (1, 2)],
        ):
            with (
                self.subTest(pairs=pairs),
                self.assertRaisesRegex(
                    ValueError, "Invalid report conflict references"
                ),
            ):
                restore_candidate(
                    context,
                    ReportClassification.model_validate(
                        {
                            "kinds": ["activity", "measurement", "status"],
                            "conflicts": [
                                {"first_line": first, "second_line": second}
                                for first, second in pairs
                            ],
                        }
                    ),
                )
        with self.assertRaisesRegex(ValueError, "Classification length"):
            restore_candidate(
                context,
                ReportClassification(kinds=["activity"], conflicts=[]),
            )

    def test_authorization_and_message_limits_precede_model_call(self) -> None:
        provider = FakeProvider({"kinds": ["activity"], "conflicts": []})
        with self.assertRaises(PermissionError):
            extract_candidate_report(
                provider,
                "mock",
                CATALOG,
                "bridge",
                SENDER,
                "unauthorized",
                "Actividad",
                DAY,
            )
        with self.assertRaises(ValueError):
            extract_candidate_report(
                provider,
                "mock",
                CATALOG,
                "bridge",
                SENDER,
                ISSUE,
                "\n".join(["a"] * 41),
                DAY,
            )
        self.assertEqual(provider.calls, 0)
        _, request = candidate_request("\n".join(["a"] * 40))
        self.assertEqual(
            request.schema.model_json_schema()["properties"]["kinds"]["maxItems"], 40
        )

    def test_baseline_request_is_unchanged(self) -> None:
        _, baseline = build_report_request(
            CATALOG, "bridge", SENDER, ISSUE, "Actividad", DAY
        )
        _, candidate = candidate_request("Actividad")
        self.assertEqual(baseline.name, "work_report")
        self.assertEqual(baseline.data, candidate.data)
        self.assertIn("facts", baseline.schema.model_json_schema()["properties"])
        self.assertNotEqual(baseline.instructions, candidate.instructions)

    def test_real_adapters_receive_same_semantic_request_offline(self) -> None:
        captured: list[dict] = []
        answer = {"kinds": ["activity", "material"], "conflicts": []}

        def mock_http(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            if request.url.path.endswith("/responses"):
                captured.append(
                    {
                        "prompt": payload["instructions"],
                        "data": json.loads(payload["input"]),
                        "schema": payload["text"]["format"]["schema"],
                        "limit": payload["max_output_tokens"],
                    }
                )
                return httpx.Response(
                    200,
                    json={
                        "status": "completed",
                        "output": [
                            {
                                "type": "message",
                                "content": [
                                    {"type": "output_text", "text": json.dumps(answer)}
                                ],
                            }
                        ],
                    },
                )
            self.assertTrue(request.url.path.endswith("/chat/completions"))
            captured.append(
                {
                    "prompt": payload["messages"][0]["content"],
                    "data": json.loads(payload["messages"][1]["content"]),
                    "schema": payload["response_format"]["schema"],
                    "limit": payload["max_tokens"],
                }
            )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {"content": json.dumps(answer)},
                        }
                    ]
                },
            )

        text = "Se reparó la bomba\nMaterial: dos juntas"
        with httpx.Client(transport=httpx.MockTransport(mock_http)) as client:
            providers = (
                OpenAIProvider(client, "https://example.invalid/v1", "test", 2000),
                LlamaCppProvider(client, "http://127.0.0.1:18085/v1", "", 2000),
            )
            results = [
                extract_candidate_report(
                    provider, "test-model", CATALOG, "bridge", SENDER, ISSUE, text, DAY
                )
                for provider in providers
            ]
        self.assertEqual(len(captured), 2)
        self.assertEqual(captured[0], captured[1])
        self.assertEqual(results[0][1], results[1][1])
        self.assertEqual(validate_report(results[0][0], results[0][1], CATALOG), ())
