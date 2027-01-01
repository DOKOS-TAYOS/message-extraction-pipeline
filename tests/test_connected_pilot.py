"""Offline restricted connected profile, database and consent regressions."""

import json
import sqlite3
import threading
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from app import desktop_service, worker
from app.data_scope import validate_scoped_settings
from app.desktop_state import DesktopBudget, DesktopState
from app.excel import read_catalog, read_mapping
from app.store import Store
from app.worker import process_one
from scripts.demo import create_examples


def configured(
    state: DesktopState,
    *,
    slot: str = "local",
    model: str = "fixture",
    key: str = "",
    endpoint: str = "",
) -> DesktopState:
    local = slot == "local"
    return state.configure(
        mode="connected",
        slot=slot,
        provider="llama_cpp" if local else "openai",
        model=model,
        endpoint=endpoint
        or ("http://127.0.0.1:8080/v1" if local else "https://api.openai.com/v1"),
        fallback="",
        timeout=120,
        credential=key,
        clear_credential=False,
        allow_remote=not local,
    ).configure_budget(
        DesktopBudget(ai_daily_call_limit=1, ai_monthly_call_limit=2)
    )


def settings(state: DesktopState, path: Path):
    return state.settings(path, path / "mapping.json", connected_pilot=True)


def test_scopes_bind_recipient_source_and_credentials(tmp_path: Path) -> None:
    local = configured(DesktopState.initial())
    cloud = configured(local, slot="cloud", key="fictional-credential")
    first = settings(local, tmp_path)
    second = settings(cloud, tmp_path)
    assert first.data_scope != second.data_scope
    assert first.data != second.data
    assert second.data.parent == first.data.parent == tmp_path / "connected"
    validate_scoped_settings(first)
    validate_scoped_settings(second)
    assert "fictional-credential" not in second.data.name
    assert settings(configured(cloud), tmp_path).data == first.data
    increased_budget = cloud.configure_budget(
        DesktopBudget(ai_daily_call_limit=2, ai_monthly_call_limit=4)
    )
    assert settings(increased_budget, tmp_path).data == second.data
    other_user = configured(
        DesktopState.initial(), slot="cloud", key="fictional-credential"
    )
    assert settings(other_user, tmp_path).data != second.data
    for different in (
        configured(cloud, slot="cloud", key="replacement-credential"),
        configured(cloud, slot="cloud", model="different-model"),
        configured(
            cloud,
            slot="cloud",
            key="fixture-eu",
            endpoint="https://eu.api.openai.com/v1",
        ),
        cloud.configure_whatsapp("12345", "a" * 32, allow_public=True),
    ):
        assert settings(different, tmp_path).data != second.data
    with_meta = cloud.configure_whatsapp("12345", "a" * 32, allow_public=True)
    assert settings(with_meta.disable_whatsapp(), tmp_path).data == second.data
    changed_meta = with_meta.configure_whatsapp("12345", "b" * 32, allow_public=True)
    assert settings(with_meta, tmp_path).data != settings(changed_meta, tmp_path).data
    demo = cloud.model_copy(update={"mode": "demo"})
    assert settings(demo, tmp_path).data_scope == ""


def test_scoped_database_rejects_unscoped_or_wrong_workspace(tmp_path: Path) -> None:
    local = configured(DesktopState.initial())
    cloud = configured(local, slot="cloud", key="fictional-credential")
    a, b = settings(local, tmp_path), settings(cloud, tmp_path)
    path = a.data / "orders.sqlite3"
    original = Store(path, data_scope=a.data_scope)
    original.ingest([("first", "synthetic", "private local fixture", 1)])
    with pytest.raises(ValueError):
        Store(path)
    with pytest.raises(ValueError, match="different connected workspace"):
        Store(path, data_scope=b.data_scope)

    clone = b.data / "orders.sqlite3"
    clone.parent.mkdir(parents=True)
    with (
        closing(sqlite3.connect(path)) as src,
        closing(sqlite3.connect(clone)) as dst,
    ):
        src.backup(dst)
    before = clone.read_bytes()
    with pytest.raises(ValueError, match="different connected workspace"):
        Store(clone, data_scope=b.data_scope)
    assert clone.read_bytes() == before
    reopened = Store(path, data_scope=a.data_scope)
    assert reopened.list_rows("SELECT text FROM messages") == [
        {"text": "private local fixture"}
    ]


def test_old_database_cannot_be_relabelled(tmp_path: Path) -> None:
    scoped = settings(configured(DesktopState.initial()), tmp_path)
    path = tmp_path / "old.sqlite3"
    original = Store(path)
    original.ingest([("old", "fixture", "old message", 1)])
    with pytest.raises(ValueError):
        Store(path, data_scope=scoped.data_scope)
    assert original.list_rows("SELECT text FROM messages") == [{"text": "old message"}]


def test_worker_rejects_wrong_scope_or_modified_recipient_before_claim(
    tmp_path: Path,
) -> None:
    local = configured(DesktopState.initial())
    cloud = configured(local, slot="cloud", key="fictional-credential")
    a, b = settings(local, tmp_path), settings(cloud, tmp_path)
    store = Store(a.data / "orders.sqlite3", data_scope=a.data_scope)
    store.ingest([("first", "fixture", "local text", 1)])
    with pytest.raises(ValueError, match="workspaces do not match"):
        process_one(store, b, None, None)
    with pytest.raises(ValueError, match="configuration changed"):
        process_one(store, replace(a, model="different-model"), None, None)
    assert not store.list_rows("SELECT id FROM jobs")
    assert not store.list_rows("SELECT day FROM inference_calls")
    assert store.list_rows("SELECT job_id FROM messages") == [{"job_id": None}]


def test_cloud_session_requires_consent_and_limits_before_files_or_listener(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "not-created"
    cloud = configured(DesktopState.initial(), slot="cloud", key="fictional-key")

    def unexpected_listener(*_args):
        pytest.fail("No unapproved cloud listener.")

    monkeypatch.setattr(desktop_service, "_listener", unexpected_listener)
    service = desktop_service.DesktopService(
        root, root / "mapping.json", connected_pilot=True
    )
    with pytest.raises(ValueError, match="explicit authorization"):
        service.start(cloud)
    assert not root.exists()
    with pytest.raises(ValueError, match="positive call limits"):
        service.start(cloud.configure_budget(DesktopBudget()), allow_remote=True)
    assert not root.exists()


def test_transaction_rejects_replaced_scope(tmp_path: Path) -> None:
    config = settings(configured(DesktopState.initial()), tmp_path)
    store = Store(config.data / "orders.sqlite3", data_scope=config.data_scope)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("UPDATE processing_scope SET scope=?", ("local-" + "0" * 64,))
    with pytest.raises(ValueError, match="different connected workspace"):
        store.ingest([("first", "fixture", "text", 1)])


def test_mock_openai_reads_only_its_workspace(tmp_path: Path) -> None:
    local = configured(DesktopState.initial())
    cloud = configured(local, slot="cloud", key="fictional-credential")
    a, b = settings(local, tmp_path), settings(cloud, tmp_path)
    b = replace(b, debounce=0, max_wait=0)
    local_store = Store(a.data / "orders.sqlite3", data_scope=a.data_scope)
    local_store.ingest([("local", "fixture", "LOCAL_ONLY_UNSENT", 1)])
    cloud_store = Store(b.data / "orders.sqlite3", data_scope=b.data_scope)
    cloud_store.ingest([("remote", "fixture", "2 kg de patata", 1)])
    create_examples(b.data)
    mapping = Path(__file__).resolve().parents[1] / "config" / "mapping.json"
    catalog = read_catalog(b.data / "catalog.xlsx", read_mapping(mapping))
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        result = {
            "intent": "new",
            "operations": [
                {
                    "action": "add",
                    "product": "patata",
                    "quantity": "2",
                    "unit": "kg",
                    "evidence": "2 kg de patata",
                }
            ],
            "delivery_date": None,
            "ambiguities": [],
            "evidence": "2 kg de patata",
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
                "usage": {"input_tokens": 10, "output_tokens": 20},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert process_one(cloud_store, b, catalog, client)
    assert len(calls) == 1
    request = calls[0]
    payload = json.loads(request.content)
    assert payload["store"] is False
    assert request.url.host == "api.openai.com"
    request_text = json.dumps(payload, ensure_ascii=False)
    assert "LOCAL_ONLY_UNSENT" not in request_text
    assert "2 kg de patata" in request_text
    assert cloud_store.list_rows("SELECT state FROM jobs") == [{"state": "review"}]
    assert local_store.list_rows("SELECT job_id FROM messages") == [{"job_id": None}]


def test_scoped_worker_ignores_environment_proxy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = settings(
        configured(DesktopState.initial(), slot="cloud", key="fictional-key"),
        tmp_path,
    )
    store = Store(config.data / "orders.sqlite3", data_scope=config.data_scope)
    seen = []

    class Client:
        def __init__(self, **kwargs):
            seen.append(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    monkeypatch.setattr(worker.httpx, "Client", Client)
    monkeypatch.setattr(worker, "run_worker_loop", lambda *_args, **_kwargs: None)
    worker.run_worker(store, config, None, threading.Event())
    assert seen[0]["trust_env"] is False
    assert seen[0]["follow_redirects"] is False
