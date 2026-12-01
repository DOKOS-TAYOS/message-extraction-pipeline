"""Synthetic files and orders for the isolated Windows installer smoke test."""

import argparse
import secrets
from pathlib import Path

from app.domain import Line, Order
from app.store import Store
from scripts.demo import create_examples


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "insert", "verify"])
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    directory = args.directory
    if args.action == "prepare":
        create_examples(directory / "data")
        (directory / ".env").write_text(
            "DEMO_MODE=1\n"
            f"ADMIN_PASSWORD={secrets.token_urlsafe(24)}\n"
            f"CSRF_SECRET={secrets.token_hex(32)}\n",
            encoding="utf-8",
        )
        (directory / "pipeline.toml").write_text(
            '[output]\nformat = "json"\n', encoding="utf-8"
        )
        return

    db = Store(directory / "data" / "orders.sqlite3")
    snapshot = Order(
        lines=[Line(sku="P001", quantity="2", unit="kg")], delivery_date=None
    ).model_dump_json()
    if args.action == "insert":
        with db.tx(write=True) as conn:
            conn.execute(
                "INSERT INTO orders(customer,snapshot,version,status,updated) VALUES(?,?,1,'open',0)",
                ("synthetic-customer", snapshot),
            )
    else:
        expected = {
            "customer": "synthetic-customer",
            "snapshot": snapshot,
            "version": 1,
        }
        assert db.list_rows("SELECT customer,snapshot,version FROM orders") == [
            expected
        ]


if __name__ == "__main__":
    main()
