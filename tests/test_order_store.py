"""Regression tests for transactional order persistence through Store."""

import sqlite3
from pathlib import Path

import pytest

from app.domain import Line, Order
from app.store import Store


def order(quantity: str) -> Order:
    return Order(
        lines=[Line(sku="P001", quantity=quantity, unit="kg")], delivery_date=None
    )


def claim(store: Store, mid: str) -> dict:
    store.ingest([(mid, "synthetic", mid, 1)])
    job = store.claim(0, 0, 10)
    assert job is not None
    return job


def reject_apply_audit(store: Store) -> None:
    with store.tx(True) as db:
        db.execute("""
            CREATE TRIGGER reject_apply_audit BEFORE INSERT ON audit
            WHEN NEW.action='apply'
            BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END
            """)


def test_failed_auto_apply_rolls_back_result_and_order(tmp_path: Path) -> None:
    store = Store(tmp_path / "orders.sqlite3")
    job = claim(store, "first")
    reject_apply_audit(store)
    with pytest.raises(sqlite3.IntegrityError, match="audit unavailable"):
        store.finish(job, order("3"), [], "synthetic result", False, True)
    assert store.list_rows("SELECT state,proposed,result FROM jobs") == [
        {"state": "processing", "proposed": None, "result": None}
    ]
    assert store.list_rows("SELECT * FROM orders") == []
    assert store.list_rows("SELECT * FROM audit") == []


def test_new_order_is_atomic_with_previous_close(tmp_path: Path) -> None:
    store = Store(tmp_path / "orders.sqlite3")
    first = claim(store, "first")
    store.finish(first, order("3"), [], "", False, True)
    second = claim(store, "second")
    store.finish(second, order("4"), [], "", False, False)
    old_orders = store.list_rows("SELECT * FROM orders")
    old_audit = store.list_rows("SELECT * FROM audit")
    reject_apply_audit(store)
    with pytest.raises(sqlite3.IntegrityError, match="audit unavailable"):
        store.resolve(second["id"], order("4"), "operator", new_order=True)
    assert store.list_rows("SELECT * FROM orders") == old_orders
    assert store.list_rows("SELECT * FROM audit") == old_audit
    assert store.list_rows("SELECT state FROM jobs WHERE id=?", (second["id"],)) == [
        {"state": "review"}
    ]
    with store.tx(True) as db:
        db.execute("DROP TRIGGER reject_apply_audit")
    store.resolve(second["id"], order("4"), "operator", new_order=True)
    assert store.list_rows("SELECT status,version FROM orders ORDER BY id") == [
        {"status": "closed", "version": 2},
        {"status": "open", "version": 1},
    ]
    assert store.list_rows("SELECT action,actor FROM audit ORDER BY id") == [
        {"action": "apply", "actor": "system"},
        {"action": "close", "actor": "operator"},
        {"action": "apply", "actor": "operator"},
    ]


def test_reprocessed_review_rejects_old_revision(tmp_path: Path) -> None:
    store = Store(tmp_path / "orders.sqlite3")
    job = claim(store, "first")
    store.finish(job, order("3"), [], "", False, False)
    store.reprocess(job["id"], 0, "operator")
    retry = store.claim(0, 0, 10)
    assert retry is not None
    store.finish(retry, order("4"), [], "", False, True)
    with pytest.raises(ValueError, match="La revisión ha cambiado"):
        store.resolve(job["id"], order("3"), "operator", revision=0)
    assert store.list_rows("SELECT * FROM orders") == []
    store.resolve(job["id"], order("4"), "operator", revision=1)
    assert store.list_rows("SELECT action FROM audit ORDER BY id") == [
        {"action": "reprocess"},
        {"action": "apply"},
    ]
