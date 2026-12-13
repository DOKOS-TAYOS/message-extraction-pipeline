"""Order context regression through the real transactional Store."""

from pathlib import Path

from app.domain import Line, Order
from app.store import Store


def order(quantity: str) -> Order:
    return Order(
        lines=[Line(sku="P001", quantity=quantity, unit="kg")], delivery_date=None
    )


def test_dependent_review_retry_and_explicit_reprocessing(tmp_path: Path) -> None:
    store = Store(tmp_path / "orders.sqlite3")
    proposed = order("3")
    changed = order("4")
    store.ingest([("first", "synthetic", "three", 1)])
    first = store.claim(0, 0, 10)
    assert first is not None
    assert first["base_snapshot"] == "null"
    store.finish(first, proposed, [], "", False, False)

    store.ingest([("second", "synthetic", "more", 2)])
    second = store.claim(0, 0, 10)
    assert second is not None
    assert second["context_job"] == first["id"]
    assert store.context(second)[0] == proposed
    assert store.review_gate(second) == {
        "state": "blocked",
        "earlier_job": first["id"],
    }

    store.resolve(first["id"], changed, "operator")
    store.recover()
    retry = store.claim(0, 0, 10)
    assert retry is not None
    assert retry["id"] == second["id"]
    assert retry["attempts"] == second["attempts"] + 1
    assert store.context(retry)[0] == proposed
    assert store.review_gate(retry)["state"] == "stale"

    store.finish(retry, proposed, [], "", False, True)
    store.reprocess(retry["id"], 0, "operator")
    refreshed = store.claim(0, 0, 10)
    assert refreshed is not None
    assert refreshed["id"] == retry["id"]
    assert refreshed["context_job"] is None
    assert refreshed["review_revision"] == 1
    assert store.context(refreshed)[0] == changed
    assert store.review_gate(refreshed)["state"] == "ready"


def test_identical_approved_predecessor_unblocks_review(tmp_path: Path) -> None:
    store = Store(tmp_path / "orders.sqlite3")
    proposal = order("3")
    store.ingest([("first", "synthetic", "three", 1)])
    first = store.claim(0, 0, 10)
    assert first is not None
    store.finish(first, proposal, [], "", False, False)
    store.ingest([("second", "synthetic", "more", 2)])
    second = store.claim(0, 0, 10)
    assert second is not None
    store.finish(second, order("5"), [], "", False, True)
    assert store.review_gate(second)["state"] == "blocked"
    store.resolve(first["id"], proposal, "operator")
    assert store.review_gate(second)["state"] == "ready"
    store.resolve(second["id"], order("5"), "operator")
    rows = store.list_rows("SELECT state FROM jobs ORDER BY id")
    assert rows == [{"state": "applied"}, {"state": "applied"}]
