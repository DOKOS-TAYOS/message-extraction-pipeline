"""Regression tests for privacy and extension boundaries; no paid API calls."""

import hashlib
import hmac
import json
import time
from dataclasses import replace
from io import BytesIO

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pydantic import BaseModel, ConfigDict

from app.domain import Extraction, Order
from app.excel import export_xlsx, read_catalog, read_mapping
from app.main import create_app
from app.outputs import JsonOutput
from app.pipeline import run_pipeline
from app.privacy import Masking
from app.providers import StructuredRequest, make_provider
from app.settings import Settings
from app.sources import identity, scoped
from app.store import Store
from app.worker import process_one
from scripts.demo import create_examples


@pytest.fixture
def setup(tmp_path):
    create_examples(tmp_path)
    settings = Settings(
        data=tmp_path,
        admin_password="test-password-not-for-production",
        csrf_secret="a" * 32,
        demo=False,
        auto_accept=True,
        meta_secret="secret",
        meta_verify="verify",
        meta_phone_id="test-phone",
        api_key="fake",
        debounce=0,
        max_wait=0,
    )
    catalog = read_catalog(tmp_path / "catalog.xlsx", read_mapping(settings.config))
    return settings, catalog, Store(tmp_path / "orders.sqlite3")


@pytest.mark.parametrize(
    "kind,value",
    [
        ("DNI", "12.345.678-z"),
        ("DNI", "12345678Z"),
        ("NIE", "X-1234567-L"),
        ("CIF", "B-12345678"),
        ("CIF", "Q1234567A"),
        ("IBAN", "ES12 1234 5678 9012 3456 7890"),
        ("IBAN", "DE89 3704 0044 0532 0130 00"),
        ("IBAN", "GB82WEST12345698765432"),
        ("EMAIL", "a.b+compras@example.com"),
        ("PHONE", "+34 612 345 678"),
    ],
)
def test_reversible_patterns(kind, value):
    masking = Masking()
    text = f"Identificador: {value}; repito: {value}."
    protected = masking.mask(text)
    assert value not in protected
    (token,) = masking.values
    assert token.startswith(f"[PII_{kind}_") and protected.count(token) == 2
    assert masking.restore(protected) == text
    assert masking.restore_identifier(token, kind) == value
    assert Masking().mask(text) != protected
    with pytest.raises(ValueError):
        Masking().restore(protected)
    with pytest.raises(ValueError):
        masking.restore_identifier(token, "OTHER")


def test_placeholder_injection_and_overlapping_ids():
    fake = "[PII_DNI_" + "a" * 32 + "]"
    iban = "ES12 1234 5678 9012 3456 7890"
    masking = Masking()
    text = f"{iban}, {fake}"
    protected = masking.mask(text)
    # UUID hex may coincidentally contain a short digit substring. Verify
    # complete coverage of the original spans, not random token contents.
    iban_token, literal_token = masking.values
    assert iban_token.startswith("[PII_IBAN_")
    assert literal_token.startswith("[PII_LITERAL_")
    assert masking.values == {iban_token: iban, literal_token: fake}
    assert protected == f"{iban_token}, {literal_token}"
    assert fake not in protected and iban not in protected
    assert masking.restore(protected) == text
    with pytest.raises(ValueError):
        masking.restore(fake)


def test_real_worker_masks_every_model_request_and_restores_evidence(setup):
    settings, catalog, store = setup
    values = [
        "12345678Z",
        "B12345678",
        "ES12 1234 5678 9012 3456 7890",
        "a@example.com",
        "34612345678",
    ]
    text = "Ponme 3 kg de tomate pera. Datos: " + ", ".join(values)
    store.ingest([("msg", values[-1], text, int(time.time()))])

    def mock(request):
        payload = json.loads(request.content)
        assert not any(value in payload["input"] for value in values)
        masked = json.loads(payload["input"])["messages"][0]["text"]
        assert "[PII_" in masked
        result = {
            "intent": "new",
            "operations": [
                {
                    "action": "add",
                    "product": "tomate pera",
                    "quantity": "3",
                    "unit": "kg",
                    "evidence": masked,
                }
            ],
            "delivery_date": None,
            "ambiguities": [],
            "evidence": masked,
        }
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": json.dumps(result)}
                        ],
                    }
                ],
                "usage": {"input_tokens": 10, "output_tokens": 10},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(mock)) as client:
        assert process_one(store, settings, catalog, client)
    job = store.list_rows("SELECT state,result FROM jobs")[0]
    assert job["state"] == "applied"
    assert not any(value in job["result"] for value in values)
    assert store.list_rows("SELECT text FROM messages")[0]["text"] == text


class Contact(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    email: str


class EchoContactProvider:
    def generate(
        self, model: str, request: StructuredRequest
    ) -> tuple[BaseModel, dict]:
        assert request.schema is Contact
        assert "@" not in request.data["message"]
        return Contact(email=request.data["message"]), {"input_tokens": 1}


def test_generic_pipeline_supports_an_unrelated_task():
    request = StructuredRequest(
        "Extract contact email.", {"message": "compras@example.com"}, Contact, "contact"
    )
    result, usage = run_pipeline(
        EchoContactProvider(),
        "test",
        request,
        lambda response, masking: masking.restore_identifier(response.email, "EMAIL"),
    )
    assert result == "compras@example.com" and usage["input_tokens"] == 1


def test_chat_provider_uses_same_privacy_and_validation(setup):
    settings, _, _ = setup
    settings = replace(
        settings,
        ai_provider="chat_completions",
        ai_base_url="https://example.invalid/v1",
        ai_api_key="test-key",
    )
    settings.validate_provider()

    def mock(request):
        assert str(request.url) == "https://example.invalid/v1/chat/completions"
        payload = json.loads(request.content)
        assert payload["response_format"]["json_schema"]["strict"] is True
        data = json.loads(payload["messages"][1]["content"])
        assert "compras@example.com" not in str(data)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps({"email": data["message"]})},
                    }
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(mock)) as client:
        request = StructuredRequest(
            "Extract contact email.",
            {"message": "compras@example.com"},
            Contact,
            "contact",
        )
        result, usage = run_pipeline(
            make_provider(client, settings),
            "test",
            request,
            lambda response, masking: masking.restore_identifier(
                response.email, "EMAIL"
            ),
        )
    assert result == "compras@example.com" and usage == {
        "input_tokens": 5,
        "output_tokens": 3,
    }


def signed(body, secret):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_multiple_whatsapp_and_mail_sources(setup, monkeypatch):
    settings, catalog, store = setup
    monkeypatch.setenv("GMAIL_SECRET", "g" * 32)
    monkeypatch.setenv("MS_SECRET", "b" * 32)
    settings = replace(
        settings,
        whatsapp_sources='{"shop2":"phone2","shop3":"phone3"}',
        json_sources='{"gmail":"GMAIL_SECRET","outlook":"MS_SECRET"}',
        output_format="json",
    )
    item = {
        "id": "same-id",
        "sender": "same-sender",
        "text": "3 kg tomate pera",
        "timestamp": 1000,
    }
    msg = {
        "id": "same-id",
        "from": "same-sender",
        "timestamp": "1000",
        "type": "text",
        "text": {"body": "3 kg tomate pera"},
    }
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": phone},
                            "messages": [msg],
                        },
                    }
                    for phone in ("test-phone", "phone2", "phone3", "ignored")
                ]
            }
        ],
    }
    body = json.dumps(payload).encode()
    generic = json.dumps({"messages": [item]}).encode()
    with TestClient(create_app(settings, start_worker=False)) as client:
        for _ in range(2):
            assert (
                client.post(
                    "/webhook",
                    content=body,
                    headers={"X-Hub-Signature-256": signed(body, "secret")},
                ).status_code
                == 200
            )
            for source, secret in [("gmail", "g" * 32), ("outlook", "b" * 32)]:
                assert (
                    client.post(
                        f"/ingest/{source}",
                        content=generic,
                        headers={"X-Source-Signature": signed(generic, secret)},
                    ).status_code
                    == 200
                )
        assert (
            client.post(
                "/ingest/outlook",
                content=generic,
                headers={"X-Source-Signature": signed(generic, "g" * 32)},
            ).status_code
            == 403
        )
        assert client.post("/ingest/unknown", content=generic).status_code == 404
        invalid = b'{"messages":[{"id":"x"}]}'
        assert (
            client.post(
                "/ingest/gmail",
                content=invalid,
                headers={"X-Source-Signature": signed(invalid, "g" * 32)},
            ).status_code
            == 400
        )
    messages = store.list_rows("SELECT id,customer FROM messages")
    assert len(messages) == 5 and len({m["id"] for m in messages}) == 5
    assert {identity(m["customer"]) for m in messages} == {
        (source, "same-sender")
        for source in ["whatsapp", "shop2", "shop3", "gmail", "outlook"]
    }
    # One customer with the same external identity on each source still has its own job.
    for _ in range(5):
        job = store.claim(0, 0, 30)
        assert len(store.context(job)[1]) == 1
        store.finish(job, None, [], "", True, True)
    assert store.claim(0, 0, 30) is None


def test_output_formats_and_source_identity(setup):
    settings, catalog, store = setup
    order = Order.model_validate(
        {
            "lines": [{"sku": "P001", "quantity": "3", "unit": "kg"}],
            "delivery_date": None,
        }
    )
    store.ingest([("m", scoped("gmail", "=a@example.com"), "message", 1000)])
    job = store.claim(0, 0, 30)
    store.finish(job, order, [], "", False, True)
    rows = store.export_rows(None)
    data = json.loads(JsonOutput().render(rows))
    assert data[0]["source"] == "gmail" and data[0]["customer"] == "=a@example.com"
    mapping = read_mapping(settings.config)
    mapping["export"]["columns"]["source"] = "I"
    blob = export_xlsx(settings.data / "template.xlsx", mapping, rows, catalog)
    wb = load_workbook(BytesIO(blob))
    ws = wb["Pedidos"]
    assert (
        ws["B2"].value == "=a@example.com"
        and ws["B2"].data_type == "s"
        and ws["I2"].value == "gmail"
    )
    wb.close()
    # A JSON-only deployment does not need a template workbook.
    (settings.data / "template.xlsx").unlink()
    with TestClient(
        create_app(replace(settings, output_format="json"), start_worker=False)
    ) as client:
        result = client.get(
            "/export", auth=(settings.admin_user, settings.admin_password)
        )
        assert result.status_code == 200 and result.json() == data
        assert "pedidos.json" in result.headers["content-disposition"]


def test_custom_task_and_deterministic_processor_are_used_by_worker(setup):
    settings, catalog, store = setup
    text = "3 kg tomate pera"
    store.ingest([("m", "customer", text, 1000)])
    calls = []

    def task(messages, current, products):
        calls.append("task")
        return StructuredRequest(
            "Custom task.", {"messages": messages}, Extraction, "custom"
        )

    class Custom:
        def generate(self, model, request):
            assert request.name == "custom"
            calls.append("provider")
            return Extraction(
                intent="new",
                operations=[],
                delivery_date=None,
                ambiguities=[],
                evidence=text,
            ), {}

    def validator(result, current, source, products):
        calls.append("validator")
        return None, ["custom decision"]

    with httpx.Client() as client:
        assert process_one(
            store,
            settings,
            catalog,
            client,
            provider=Custom(),
            task=task,
            validator=validator,
        )
    assert calls == ["task", "provider", "validator"]
    assert store.list_rows("SELECT state,issues FROM jobs")[0] == {
        "state": "review",
        "issues": '["custom decision"]',
    }


def test_privacy_masks_variant_iban_and_malformed_cif():
    values = ["ES12  1234  5678  9012  3456  7890", "B1234567Z"]
    masking = Masking()
    text = "; ".join(values)
    protected = masking.mask(text)
    assert all(value not in protected for value in values)
    assert masking.restore(protected) == text
    with pytest.raises(ValueError):
        masking.mask_tree({"account": 612345678})


def test_meta_rejects_null_or_fractional_fields(setup):
    settings, _, store = setup

    def payload(message: dict) -> bytes:
        return json.dumps(
            {
                "object": "whatsapp_business_account",
                "entry": [
                    {
                        "changes": [
                            {
                                "field": "messages",
                                "value": {
                                    "metadata": {"phone_number_id": "test-phone"},
                                    "messages": [message],
                                },
                            }
                        ]
                    }
                ],
            }
        ).encode()

    valid = {
        "id": "m",
        "from": "sender",
        "timestamp": "1000",
        "type": "text",
        "text": {"body": "message"},
    }
    with TestClient(create_app(settings, start_worker=False)) as client:
        for message in [
            {**valid, "id": None},
            {**valid, "from": None},
            {**valid, "timestamp": 1.5},
            {**valid, "text": {"body": None}},
        ]:
            body = payload(message)
            response = client.post(
                "/webhook",
                content=body,
                headers={"X-Hub-Signature-256": signed(body, "secret")},
            )
            assert response.status_code == 400
    assert store.list_rows("SELECT * FROM messages") == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("sender", "bad\x01sender"),
        ("id", "   "),
        ("sender", "\ud800"),
        ("text", "\ud800"),
    ],
)
def test_ingress_rejects_invalid_identifiers_and_unicode(field, value):
    from app.sources import Incoming

    message = {"id": "abc", "sender": "customer", "text": "hello", "timestamp": 1}
    message[field] = value
    with pytest.raises(ValueError):
        Incoming.model_validate(message)


def test_source_configuration_rejects_duplicate_names():
    from app.sources import source_configs

    with pytest.raises(ValueError, match="Duplicate source name"):
        source_configs('{"sales":"FIRST","sales":"SECOND"}')


def test_azure_openai_uses_same_privacy_boundary() -> None:
    settings = Settings(
        ai_provider="azure_openai",
        ai_base_url="https://synthetic.openai.azure.com/openai/v1/",
        ai_api_key="synthetic-azure-key",
    )
    settings.validate_provider()
    for invalid in (
        "https://synthetic.openai.azure.com.evil.invalid/openai/v1",
        "https://synthetic.openai.azure.com@evil.invalid/openai/v1",
        "https://synthetic.openai.azure.com/openai/v1?secret=yes",
        "http://synthetic.openai.azure.com/openai/v1",
    ):
        with pytest.raises(ValueError):
            replace(settings, ai_base_url=invalid).validate_provider()
    replace(
        settings,
        ai_base_url="https://synthetic.services.ai.azure.com/openai/v1",
    ).validate_provider()

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == (
            "https://synthetic.openai.azure.com/openai/v1/chat/completions"
        )
        assert request.headers["api-key"] == settings.ai_api_key
        assert "Authorization" not in request.headers
        assert b"compras@example.com" not in request.content
        payload = json.loads(request.content)
        assert payload["model"] == "tenant-deployment"
        assert payload["response_format"]["json_schema"]["strict"] is True
        data = json.loads(payload["messages"][1]["content"])
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps({"email": data["message"]})},
                    }
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result, usage = run_pipeline(
            make_provider(client, settings),
            "tenant-deployment",
            StructuredRequest(
                "Extract contact email.",
                {"message": "compras@example.com"},
                Contact,
                "contact",
            ),
            lambda response, masking: masking.restore_identifier(
                response.email, "EMAIL"
            ),
        )
    assert result == "compras@example.com"
    assert usage == {"input_tokens": 5, "output_tokens": 3}
