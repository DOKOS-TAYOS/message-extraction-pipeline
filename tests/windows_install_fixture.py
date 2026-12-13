"""Synthetic files and orders for the isolated Windows installer smoke test."""

import argparse
import secrets
import shutil
from pathlib import Path

from app.domain import Line, Order
from app.store import Store
from app.time_catalog_coordinator import CatalogCoordinator
from app.time_catalog_snapshot import (
    MANIFEST_FILENAME,
    load_time_snapshot,
    prepare_manifest,
)
from scripts.demo import create_examples


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "prepare",
            "insert",
            "verify",
            "prepare-time-pilot",
            "prepare-report-pilot",
        ],
    )
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    directory = args.directory
    if args.action in {"prepare-time-pilot", "prepare-report-pilot"}:
        module = (
            "time_tracking" if args.action == "prepare-time-pilot" else "work_reports"
        )
        directory.mkdir(parents=True, exist_ok=False)
        (directory / ".env").write_text("DEMO_MODE=1\n", encoding="utf-8")
        (directory / "pipeline.toml").write_text(
            f'[task]\nmodule = "{module}"\n', encoding="utf-8"
        )
        root = directory / "data" / "catalog"
        generation = root / "incoming"
        shutil.copytree(
            Path(__file__).parent / "fixtures" / "time_tracking", generation
        )
        (generation / MANIFEST_FILENAME).write_bytes(prepare_manifest(generation))
        fingerprint = load_time_snapshot(generation).fingerprint
        generation.rename(root / fingerprint)
        CatalogCoordinator(root).publish(fingerprint, expected=None)
        return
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
