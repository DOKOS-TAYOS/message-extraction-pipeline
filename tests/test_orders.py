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

from app.domain import Catalog, Extraction, Line, Operation, Order, propose
from app.excel import export_xlsx, read_catalog, read_mapping
from app.llm import redact
from app.main import create_app
from app.order_task import PROMPT
from app.settings import Settings
from app.store import Store
from app.worker import process_one
from scripts.demo import create_examples
from scripts.evaluate import evaluate_case
from scripts.maintenance import backup, purge_processed_text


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
    mapping = read_mapping(settings.config)
    catalog = read_catalog(tmp_path / "catalog.xlsx", mapping)
    store = Store(tmp_path / "orders.sqlite3")
    return settings, catalog, store


def extraction(
    text,
    *,
    action="add",
    intent="new",
    product="Tomate pera",
    qty="3",
    unit="kg",
    date=None,
):
    return Extraction(
        intent=intent,
        operations=[
            Operation(
                action=action, product=product, quantity=qty, unit=unit, evidence=text
            )
        ],
        delivery_date=date,
        ambiguities=[],
        evidence=text,
    )


def mock_client(*results):
    queue = iter(results)

    def transport(request):
        payload = json.loads(request.content)
        assert payload["store"] is False
        assert payload["text"]["format"]["strict"] is True
        assert "fake" not in str(payload)
        result = next(queue)
        if isinstance(result, int):
            return httpx.Response(result)
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": result.model_dump_json()}
                        ],
                    }
                ],
                "usage": {"input_tokens": 100, "output_tokens": 50},
            },
        )

    return httpx.Client(transport=httpx.MockTransport(transport))


def ingest(store, mid, text, ts=None, customer="34612345678"):
    return store.ingest([(mid, customer, text, ts or int(time.time()))])


def state(store):
    return store.list_rows("SELECT state FROM jobs ORDER BY id")[-1]["state"]


def current(store):
    row = store.list_rows("SELECT snapshot FROM orders WHERE status='open'")[0]
    return Order.model_validate_json(row["snapshot"])


def test_create_modify_deduplicate_and_export(setup):
    s, c, db = setup
    text = "Ponme 3 kg de tomate pera para 2026-12-01"
    assert ingest(db, "m1", text) == 1
    assert ingest(db, "m1", text) == 0
    with mock_client(extraction(text, date="2026-12-01")) as client:
        assert process_one(db, s, c, client)
        assert not process_one(db, s, c, client)
    assert state(db) == "applied"
    assert current(db).lines[0].quantity == "3"
    text = "Mejor 5 kg de tomate pera"
    ingest(db, "m2", text)
    with mock_client(
        extraction(text, action="set", intent="modify", qty="5")
    ) as client:
        process_one(db, s, c, client)
    assert current(db).lines[0].quantity == "5"
    assert current(db).delivery_date == "2026-12-01"
    assert len(db.list_rows("SELECT * FROM orders")) == 1
    mapping = read_mapping(s.config)
    result = export_xlsx(
        s.data / "template.xlsx", mapping, db.export_rows("2026-12-01"), c
    )
    wb = load_workbook(BytesIO(result))
    ws = wb["Pedidos"]
    assert (
        ws["C2"].value == "P001"
        and ws["E2"].value == 5
        and ws["G2"].number_format == "dd/mm/yyyy"
    )
    assert ws["A1"].value == "Pedido"
    wb.close()


@pytest.mark.parametrize(
    "product,qty,unit,evidence",
    [
        ("tomte pera", "3", "kg", "3 kg tomte pera"),
        ("producto inexistente", "3", "kg", "3 kg producto inexistente"),
        ("Tomate pera", "-1", "kg", "3 kg tomate pera"),
        ("Tomate pera", "3", "caja", "3 cajas tomate pera"),
        ("Tomate pera", "3", "kg", "not in message"),
    ],
)
def test_uncertain_proposals(setup, product, qty, unit, evidence):
    _, catalog, _ = setup
    source = "3 kg tomte pera; 3 kg producto inexistente; 3 kg tomate pera; 3 cajas tomate pera"
    result = extraction(source, product=product, qty=qty, unit=unit)
    result.operations[0].evidence = evidence
    _, issues = propose(result, None, source, catalog)
    assert issues


def test_review_does_not_block_inference_but_blocks_export(setup):
    s, c, db = setup
    text = "Ponme 3 kg de tomte pera"
    ingest(db, "m1", text)
    with mock_client(extraction(text, product="tomte pera")) as client:
        process_one(db, s, c, client)
    assert state(db) == "review"
    ingest(db, "m2", "gracias")
    second = db.claim(0, 0, 30)
    assert second["context_job"] == 1
    db.finish(second, None, [], "", True, True)
    assert db.review_gate(second)["state"] == "blocked"
    with pytest.raises(ValueError):
        db.export_rows(None)
    db.resolve(
        1,
        Order(lines=[Line(sku="P001", quantity="3", unit="kg")], delivery_date=None),
        "operator",
    )
    assert db.claim(0, 0, 30) is None
    assert db.list_rows("SELECT state FROM jobs WHERE id=2")[0]["state"] == "review"


def test_cancel_prompt_contract() -> None:
    assert "use intent cancel, operations [], and delivery_date null" in PROMPT
    assert "even when the open order contains lines or a delivery date" in PROMPT
    assert "Removing lines is modify with remove operations" in PROMPT
    assert "leaves cancellation scope unclear, is ambiguous" in PROMPT


def test_non_order_and_cancel(setup):
    s, c, db = setup
    text = "Buenos días"
    ingest(db, "m1", text)
    result = Extraction(
        intent="non_order",
        operations=[],
        delivery_date=None,
        ambiguities=[],
        evidence=text,
    )
    with mock_client(result) as client:
        process_one(db, s, c, client)
    assert state(db) == "ignored"
    assert not db.list_rows("SELECT * FROM orders")
    text = "3 kg tomate pera"
    ingest(db, "m2", text)
    with mock_client(extraction(text)) as client:
        process_one(db, s, c, client)
    text = "Cancela todo"
    ingest(db, "m3", text)
    result = Extraction(
        intent="cancel",
        operations=[],
        delivery_date=None,
        ambiguities=[],
        evidence=text,
    )
    with mock_client(result) as client:
        process_one(db, s, c, client)
    assert state(db) == "review"
    db.resolve(3, Order(lines=[], delivery_date=None), "operator")
    assert db.export_rows(None) == []


def test_recover_and_retry(setup):
    s, c, db = setup
    ingest(db, "m1", "3 kg tomate pera")
    job = db.claim(0, 0, 30)
    assert job["attempts"] == 1
    db.recover()
    with mock_client(503) as client:
        process_one(db, replace(s, max_attempts=2), c, client)
    assert state(db) == "queued"
    assert not db.list_rows("SELECT * FROM orders")


def test_late_message_requires_review(setup):
    s, c, db = setup
    text = "3 kg tomate pera"
    ingest(db, "m1", text, ts=1000)
    with mock_client(extraction(text)) as client:
        process_one(db, s, c, client)
    text = "Mejor 5 kg tomate pera"
    ingest(db, "m2", text, ts=999)
    with mock_client(
        extraction(text, action="set", intent="modify", qty="5")
    ) as client:
        process_one(db, s, c, client)
    assert state(db) == "review"
    assert current(db).lines[0].quantity == "3"


def test_signed_webhook_and_auth(setup):
    s, c, db = setup
    app = create_app(s, start_worker=False)
    auth = (s.admin_user, s.admin_password)
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": "test-phone"},
                            "messages": [
                                {
                                    "id": "wamid.1",
                                    "from": "34612345678",
                                    "timestamp": "1000",
                                    "type": "text",
                                    "text": {"body": "3 kg tomate pera"},
                                }
                            ],
                        },
                    }
                ]
            }
        ],
    }
    body = json.dumps(payload).encode()
    signature = (
        "sha256=" + hmac.new(s.meta_secret.encode(), body, hashlib.sha256).hexdigest()
    )
    with TestClient(app) as client:
        assert client.get("/").status_code == 401
        assert client.get("/", auth=auth).status_code == 200
        assert (
            client.get(
                "/webhook",
                params={
                    "hub.mode": "subscribe",
                    "hub.verify_token": "verify",
                    "hub.challenge": "123",
                },
            ).text
            == "123"
        )
        assert client.post("/webhook", content=body).status_code == 403
        for _ in range(2):
            assert (
                client.post(
                    "/webhook", content=body, headers={"X-Hub-Signature-256": signature}
                ).status_code
                == 200
            )
        assert len(db.list_rows("SELECT * FROM messages")) == 1
        assert (
            client.post(
                "/orders/1/close", auth=auth, data={"csrf": "wrong"}
            ).status_code
            == 403
        )


def test_ui_review_and_export(setup):
    s, c, db = setup
    text = "3 kg tomate pera <script>alert(1)</script>"
    ingest(db, "m1", text, customer="=1+1")
    with mock_client(extraction(text)) as http:
        process_one(db, replace(s, auto_accept=False), c, http)
    csrf = hmac.new(
        s.csrf_secret.encode(), s.admin_user.encode(), hashlib.sha256
    ).hexdigest()
    with TestClient(create_app(s, start_worker=False)) as client:
        auth = (s.admin_user, s.admin_password)
        res = client.get("/reviews/1", auth=auth)
        assert (
            res.status_code == 200
            and "&lt;script&gt;" in res.text
            and "<script>alert(1)" not in res.text
        )
        res = client.post(
            "/reviews/1",
            auth=auth,
            data={
                "csrf": csrf,
                "action": "apply",
                "sku": "P001",
                "qty": "3",
                "delivery": "2026-12-01",
            },
            follow_redirects=False,
        )
        assert res.status_code == 303
        blob = client.get("/export", auth=auth).content
        wb = load_workbook(BytesIO(blob))
        assert wb["Pedidos"]["B2"].data_type == "s"
        wb.close()


def test_redaction_backup_retention(setup):
    s, c, db = setup
    assert "612345678" not in redact(
        "llama 612345678 o a@example.com DNI 12345678Z", ""
    )
    text = "3 kg tomate pera"
    ingest(db, "m1", text)
    with mock_client(extraction(text)) as client:
        process_one(db, s, c, client)
    with db.tx(True) as sql:
        sql.execute("UPDATE jobs SET finished=0")
    assert purge_processed_text(db, 1) == 1
    assert db.list_rows("SELECT text FROM messages")[0]["text"] == ""
    assert current(db).lines[0].quantity == "3"
    assert backup(db.path, s.data / "backup").exists()


def test_grouped_messages_and_sequential_operations(setup):
    s, c, db = setup
    first = "Ponme 3 kg de tomate pera"
    second = "Mejor 5 kg de tomate pera"
    ingest(db, "m1", first, ts=1000)
    ingest(db, "m2", second, ts=1001)
    result = extraction(first)
    result.operations.append(
        Operation(
            action="set",
            product="Tomate pera",
            quantity="5",
            unit="kg",
            evidence=second,
        )
    )
    with mock_client(result) as client:
        process_one(db, s, c, client)
    assert current(db).lines[0].quantity == "5"
    assert len(db.list_rows("SELECT * FROM jobs")) == 1
    assert len(db.list_rows("SELECT * FROM usage")) == 1


def test_fallback_does_not_override_uncertainty(setup):
    s, c, db = setup
    text = "Ponme 3 kg de tomte pera"
    ingest(db, "m1", text)
    first = extraction(text, product="tomte pera")
    second = extraction(text, product="Tomate pera")
    with mock_client(first, second) as client:
        process_one(db, replace(s, fallback="gpt-6.2-sol"), c, client)
    assert state(db) == "review"
    assert not db.list_rows("SELECT * FROM orders")
    assert len(db.list_rows("SELECT * FROM usage")) == 2


def test_template_protects_formulas(setup):
    s, c, db = setup
    path = s.data / "template.xlsx"
    wb = load_workbook(path)
    ws = wb["Pedidos"]
    ws["I2"] = "=E2*2"
    wb.save(path)
    wb.close()
    mapping = read_mapping(s.config)
    data = export_xlsx(path, mapping, [], c)
    wb = load_workbook(BytesIO(data))
    assert wb["Pedidos"]["I2"].value == "=E2*2"
    wb.close()
    wb = load_workbook(path)
    wb["Pedidos"]["E2"] = "=1+1"
    wb.save(path)
    wb.close()
    with pytest.raises(ValueError):
        export_xlsx(path, mapping, [], c)


def test_close_and_start_new_order(setup):
    s, c, db = setup
    text = "3 kg tomate pera"
    ingest(db, "m1", text)
    with mock_client(extraction(text)) as client:
        process_one(db, s, c, client)
    text = "Otro pedido: 2 cajas leche entera"
    ingest(db, "m2", text)
    with mock_client(
        extraction(text, product="Leche entera", qty="2", unit="caja")
    ) as client:
        process_one(db, s, c, client)
    assert state(db) == "review"
    db.resolve(
        2,
        Order(lines=[Line(sku="P003", quantity="2", unit="caja")], delivery_date=None),
        "operator",
        True,
    )
    assert current(db).lines[0].sku == "P003"
    assert db.list_rows("SELECT status FROM orders ORDER BY id") == [
        {"status": "closed"},
        {"status": "open"},
    ]


def test_unmentioned_product_requires_review(setup):
    _, catalog, _ = setup
    source = "Ponme 3 kg de algo"
    order, issues = propose(extraction(source), None, source, catalog)
    assert order is not None and issues


@pytest.mark.parametrize(
    "text,qty,delivery",
    [
        ("3 kg tomate pera", "30", None),
        ("3 kg tomate pera y 8 kg patata", "8", None),
        ("-3 kg tomate pera", "3", None),
        ("3 kg tomate pera mañana", "3", "2026-12-10"),
        ("3 kg tomate pera", "3", "2026-12-10"),
    ],
)
def test_unsupported_quantity_or_date_requires_review(setup, text, qty, delivery):
    s, c, db = setup
    ingest(db, "m1", text)
    with mock_client(extraction(text, qty=qty, date=delivery)) as client:
        process_one(db, s, c, client)
    assert state(db) == "review"
    assert not db.list_rows("SELECT * FROM orders")


def test_fallback_failure_preserves_primary_proposal(setup):
    s, c, db = setup
    text = "3 kg tomte pera"
    ingest(db, "m1", text)
    with mock_client(extraction(text, product="tomte pera"), 503) as client:
        process_one(db, replace(s, fallback="fallback"), c, client)
    row = db.list_rows("SELECT state,proposed,attempts FROM jobs")[0]
    assert row["state"] == "review" and row["attempts"] == 1
    assert Order.model_validate_json(row["proposed"]).lines[0].quantity == "3"


def test_stale_job_attempt_cannot_finish_or_fail(setup):
    _, _, db = setup
    ingest(db, "m1", "3 kg tomate pera")
    old = db.claim(0, 0, 30)
    db.recover()
    new = db.claim(0, 0, 30)
    db.fail(old, "stale failure", 1)
    assert state(db) == "processing"
    with pytest.raises(ValueError):
        db.finish(old, None, [], "", True, True)
    db.finish(new, None, [], "", True, True)
    with pytest.raises(ValueError):
        db.finish(new, None, [], "", True, True)
    assert state(db) == "ignored"
    assert len(db.list_rows("SELECT * FROM audit")) == 1


def test_form_and_signature_bad_inputs_are_rejected(setup):
    s, _, db = setup
    with TestClient(create_app(s, start_worker=False)) as client:
        auth = (s.admin_user, s.admin_password)
        assert (
            client.get(
                "/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "é"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/webhook", content=b"{}", headers={"X-Hub-Signature-256": b"\xff"}
            ).status_code
            == 403
        )
        assert (
            client.post("/reviews/1", auth=auth, data={"csrf": "é"}).status_code == 403
        )
        assert (
            client.post(
                "/reviews/1", auth=auth, files={"x": ("a.txt", b"a")}
            ).status_code
            == 415
        )
        assert (
            client.post(
                "/reviews/1",
                auth=auth,
                content="x=1&" * 501,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/reviews/1",
                auth=auth,
                content=b"x=" + b"a" * 100001,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            ).status_code
            == 413
        )
        assert (
            client.get(
                "/export", auth=auth, params={"delivery": "20261201"}
            ).status_code
            == 409
        )


def test_excel_rejects_case_insensitive_duplicate_columns(setup):
    s, c, _ = setup
    mapping = read_mapping(s.config)
    mapping["export"]["columns"]["customer"] = "a"
    with pytest.raises(ValueError):
        export_xlsx(s.data / "template.xlsx", mapping, [], c)


def test_catalog_duplicate_columns_and_merged_input_rejected(setup):
    s, c, _ = setup
    mapping = read_mapping(s.config)
    mapping["catalog"]["columns"]["name"] = "a"
    with pytest.raises(ValueError):
        read_catalog(s.data / "catalog.xlsx", mapping)
    wb = load_workbook(s.data / "template.xlsx")
    wb["Pedidos"].merge_cells("B2:C2")
    wb.save(s.data / "template.xlsx")
    wb.close()
    with pytest.raises(ValueError):
        export_xlsx(s.data / "template.xlsx", read_mapping(s.config), [], c)


def test_ambiguous_thousands_separator_requires_review(setup):
    _, c, _ = setup
    text = "1.000 kg tomate pera"
    _, issues = propose(extraction(text, qty="1"), None, text, c)
    assert issues


@pytest.mark.parametrize(
    "source,evidence",
    [
        ("13 kg tomate pera", "3 kg tomate pera"),
        ("1,3 kg tomate pera", "3 kg tomate pera"),
        ("- 3 kg tomate pera", "3 kg tomate pera"),
        ("- 3 kg tomate pera", "- 3 kg tomate pera"),
        ("−3 kg tomate pera", "3 kg tomate pera"),
    ],
)
def test_partial_or_signed_quantity_evidence_requires_review(setup, source, evidence):
    _, catalog, _ = setup
    result = extraction(source)
    result.operations[0].evidence = evidence
    _, issues = propose(result, None, source, catalog)
    assert issues


def test_reused_operation_evidence_requires_review(setup):
    _, catalog, _ = setup
    source = "3 kg tomate pera"
    result = extraction(source)
    result.operations.append(result.operations[0].model_copy())
    _, issues = propose(result, None, source, catalog)
    assert any("Evidencia reutilizada" in issue for issue in issues)


def test_dashboard_prioritizes_open_orders_and_has_pagination(setup):
    s, _, db = setup
    order = Order(lines=[Line(sku="P001", quantity="3", unit="kg")], delivery_date=None)
    with db.tx(True) as conn:
        conn.executemany(
            "INSERT INTO orders(customer,snapshot,version,status,updated) VALUES(?,?,1,?,0)",
            [
                (f"client-{i}", order.model_dump_json(), "open" if i == 0 else "closed")
                for i in range(102)
            ],
        )
    with TestClient(create_app(s, start_worker=False)) as client:
        auth = (s.admin_user, s.admin_password)
        first = client.get("/", auth=auth)
        assert (
            first.status_code == 200
            and "client-0 " in first.text
            and "offset=100" in first.text
        )
        second = client.get("/?offset=100", auth=auth)
        assert (
            second.status_code == 200
            and "client-1 " in second.text
            and "offset=0" in second.text
        )
        assert client.get("/?offset=-1", auth=auth).status_code == 422


@pytest.mark.parametrize("row", [2.5, True, "2"])
def test_export_rejects_noninteger_row_mapping(setup, row):
    s, catalog, _ = setup
    mapping = read_mapping(s.config)
    mapping["export"]["first_row"] = row
    with pytest.raises(ValueError):
        export_xlsx(s.data / "template.xlsx", mapping, [], catalog)


@pytest.mark.parametrize("scope", ["apply", "new"])
def test_ambiguous_order_offers_independent_review_drafts(setup, scope: str) -> None:
    s, c, db = setup
    s = replace(s, site_api_token="b" * 40, site_api_allow_orders=True)

    first = "2 cajas de leche entera para 2026-12-01"
    ingest(db, "m1", first, ts=1000)
    with mock_client(
        extraction(
            first, product="Leche entera", qty="2", unit="caja", date="2026-12-01"
        )
    ) as client:
        assert process_one(db, s, c, client)
    assert state(db) == "applied"
    previous = current(db)

    items = [
        ("Pechuga de pollo", "4", "kg", "4 kg de pechuga de pollo"),
        ("Aguacates", "10", "kg", "10 kg de aguacates"),
        ("Nata", "5", "litros", "5 litros de nata"),
        ("Atún en conserva", "20", "paquetes", "20 paquetes de atún en conserva"),
    ]
    text = "Puedes ponerme " + ", ".join(item[3] for item in items)
    result = Extraction(
        intent="ambiguous",
        operations=[
            Operation(action="add", product=p, quantity=q, unit=u, evidence=e)
            for p, q, u, e in items
        ],
        delivery_date=None,
        ambiguities=["No está claro si es otro pedido"],
        evidence=text,
    )
    ingest(db, "m2", text, ts=1001)
    with mock_client(result) as client:
        assert process_one(db, s, c, client)
    assert state(db) == "review"
    assert current(db) == previous
    assert len(db.list_rows("SELECT * FROM usage")) == 2

    with TestClient(create_app(s, start_worker=False)) as client:
        headers = {"Authorization": f"Bearer {s.site_api_token}"}
        auth = (s.admin_user, s.admin_password)
        review = client.get("/api/v1/reviews/2", headers=headers).json()
        options = review["review_options"]
        assert review["proposed"] == options["apply"]
        expected = {"P026": "4", "P018": "10", "P025": "5", "P039": "20"}
        assert {
            line["sku"]: line["quantity"] for line in options["apply"]["lines"]
        } == {"P003": "2", **expected}
        assert {
            line["sku"]: line["quantity"] for line in options["new"]["lines"]
        } == expected
        assert {line["sku"]: line["unit"] for line in options["new"]["lines"]} == {
            "P026": "kg",
            "P018": "kg",
            "P025": "litro",
            "P039": "pack",
        }
        assert options["apply"]["delivery_date"] == "2026-12-01"
        assert options["new"]["delivery_date"] is None
        assert "Intención ambigua" in review["issues"]

        page = client.get(f"/reviews/2?scope={scope}", auth=auth)
        assert page.status_code == 200
        assert f'name="scope" value="{scope}"' in page.text
        assert 'value="P026" selected' in page.text
        assert ('value="P003" selected' in page.text) == (scope == "apply")

        payload = {
            "action": scope,
            "revision": review["review_revision"],
            "order": options[scope],
        }
        endpoint = "/api/v1/reviews/2/resolve"
        assert client.post(endpoint, headers=headers, json=payload).status_code == 409
        assert current(db) == previous
        payload["scope"] = scope
        assert client.post(endpoint, headers=headers, json=payload).status_code == 200

    assert current(db) == Order.model_validate(options[scope])
    statuses = db.list_rows("SELECT status,snapshot FROM orders ORDER BY id")
    if scope == "new":
        assert [row["status"] for row in statuses] == ["closed", "open"]
        assert Order.model_validate_json(statuses[0]["snapshot"]) == previous
    else:
        assert [row["status"] for row in statuses] == ["open"]


def test_ambiguous_drafts_handle_overlap_and_reject_unsupported_lines(setup) -> None:
    _, catalog, _ = setup
    previous = Order(
        lines=[Line(sku="P003", quantity="2", unit="caja")],
        delivery_date="2026-12-01",
    )
    text = "3 cajas de leche entera"
    result = extraction(
        text, intent="ambiguous", product="Leche entera", qty="3", unit="caja"
    )
    result.operations.extend(
        [
            result.operations[0].model_copy(),
            Operation(
                action="add",
                product="Tomate pera",
                quantity="99",
                unit="kg",
                evidence="99 kg de tomate pera",
            ),
        ]
    )
    apply, issues = propose(result, previous, text, catalog)
    new, _ = propose(result, previous, text, catalog, ambiguous_as_new=True)
    assert apply == Order(
        lines=[Line(sku="P003", quantity="5", unit="caja")],
        delivery_date="2026-12-01",
    )
    assert new == Order(
        lines=[Line(sku="P003", quantity="3", unit="caja")],
        delivery_date=None,
    )
    assert "Intención ambigua" in issues
    assert "Operación sin evidencia textual" in issues
    assert any("Evidencia reutilizada" in issue for issue in issues)
    result.operations = [result.operations[-1]]
    assert propose(result, previous, text, catalog)[0] is None


def test_ambiguous_new_choice_invalidates_dependent_snapshot(setup) -> None:
    s, c, db = setup
    text = "2 cajas de leche entera"
    ingest(db, "m1", text, ts=1000)
    with mock_client(
        extraction(text, product="Leche entera", qty="2", unit="caja")
    ) as client:
        process_one(db, s, c, client)
    text = "3 kg de tomate pera"
    ingest(db, "m2", text, ts=1001)
    with mock_client(extraction(text, intent="ambiguous")) as client:
        process_one(db, s, c, client)
    text = "Añade 1 kg de patata"
    ingest(db, "m3", text, ts=1002)
    with mock_client(
        extraction(text, intent="modify", product="Patata", qty="1")
    ) as client:
        process_one(db, s, c, client)

    second = db.list_rows("SELECT * FROM jobs WHERE id=2")[0]
    third = db.list_rows("SELECT * FROM jobs WHERE id=3")[0]
    assert db.review_gate(third)["state"] == "blocked"
    draft = json.loads(second["review_options"])["new"]
    db.resolve(2, Order.model_validate(draft), "operator", True, 0, "new")
    assert db.review_gate(third)["state"] == "stale"
    with pytest.raises(ValueError):
        db.resolve(3, Order.model_validate_json(third["proposed"]), "operator")
    db.reprocess(3, 0, "operator")
    with mock_client(
        extraction(text, intent="modify", product="Patata", qty="1")
    ) as client:
        process_one(db, s, c, client)
    third = db.list_rows("SELECT * FROM jobs WHERE id=3")[0]
    assert third["review_revision"] == 1
    assert third["state"] == "review"
    assert db.review_gate(third)["state"] == "ready"


@pytest.mark.parametrize(
    ("source", "evidence"),
    [
        ("Ponme 1/2 kg tomate pera", "1/2 kg tomate pera"),
        ("Ponme 1 / 2 kg tomate pera", "2 kg tomate pera"),
        ("Ponme 1⁄2 kg tomate pera", "2 kg tomate pera"),
        ("Ponme 1:2 kg tomate pera", "2 kg tomate pera"),
    ],
)
def test_fraction_denominator_is_not_order_quantity(
    setup, source: str, evidence: str
) -> None:
    s, catalog, store = setup
    result = extraction(source, qty="2")
    result.operations[0].evidence = evidence
    _, issues = propose(result, None, source, catalog)
    assert issues
    ingest(store, "fraction", source)
    with mock_client(result) as client:
        process_one(store, s, catalog, client)
    assert state(store) == "review"
    assert not store.list_rows("SELECT * FROM orders")


def test_overlapping_evidence_cannot_auto_apply_twice(setup) -> None:
    s, catalog, store = setup
    source = "Ponme 3 kg tomate pera"
    result = extraction(source)
    result.operations.append(
        result.operations[0].model_copy(update={"evidence": "3 kg tomate pera"})
    )
    ingest(store, "overlap", source)
    with mock_client(result) as client:
        process_one(store, s, catalog, client)
    assert state(store) == "review"
    assert not store.list_rows("SELECT * FROM orders")
    assert (
        "Evidencia reutilizada"
        in store.list_rows("SELECT issues FROM jobs")[0]["issues"]
    )


def test_separate_evidence_for_same_product_is_valid(setup) -> None:
    _, catalog, _ = setup
    source = "Ponme 3 kg tomate pera. Añade 2 kg tomate pera"
    result = extraction("3 kg tomate pera")
    result.operations.append(extraction("2 kg tomate pera", qty="2").operations[0])
    proposal, issues = propose(result, None, source, catalog)
    assert not issues
    assert proposal is not None and proposal.lines[0].quantity == "5"


def test_explicit_total_repair_worker_and_evaluator(
    setup: tuple[Settings, Catalog, Store],
) -> None:
    settings, catalog, db = setup
    first = "Ponme 5 kg de tomate pera"
    ingest(db, "total-before", first)
    with mock_client(extraction(first, qty="5")) as client:
        assert process_one(db, settings, catalog, client)
    assert state(db) == "applied"
    previous = current(db)
    text = "En total quiero 1 kg de tomate pera"
    result = extraction(text, intent="modify", action="add", qty="1")
    ingest(db, "total-after", text)
    with mock_client(result, result) as client:
        assert process_one(db, settings, catalog, client)
        job = db.list_rows("SELECT id,state,proposed,result FROM jobs ORDER BY id")[-1]
        assert job["state"] == "review"
        assert current(db) == previous
        proposed = Order.model_validate_json(job["proposed"])
        assert proposed.lines == [Line(sku="P001", quantity="1", unit="kg")]
        assert (
            json.loads(job["result"])["extraction"]["operations"][0]["action"] == "add"
        )
        events = db.list_rows(
            "SELECT data FROM flow_events WHERE phase='validation_finished' ORDER BY id"
        )
        assert json.loads(events[-1]["data"])["explicit_total_corrected"] is True
        row = evaluate_case(
            {
                "case_id": "total-integration",
                "category": "modify",
                "line": 1,
                "messages": [{"text": text, "date": "2026-12-10T10:00:00+01:00"}],
                "source": text,
                "current": previous,
                "expected_intent": "modify",
                "expected_order": proposed,
                "expected_review": True,
            },
            client,
            settings,
            settings.model,
            catalog,
            capture_extraction=True,
        )
    assert row["error"] is None
    assert row["exact"] and row["review"]
    assert row["issue_codes"] == ["operation_semantics"]
    assert row["extraction"]["operations"][0]["action"] == "add"
