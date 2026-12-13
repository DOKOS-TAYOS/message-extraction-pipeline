"""Synthetic files and orders for the isolated Windows installer smoke test."""

import argparse
import secrets
import shutil
from pathlib import Path

from app.domain import Line, Order
from app.report_backup import backup_report_store, restore_report_store
from app.report_store import ReportStore
from app.store import Store
from app.time_backup import backup_time_store, restore_time_store
from app.time_catalog_coordinator import CatalogCoordinator
from app.time_catalog_snapshot import (
    MANIFEST_FILENAME,
    load_time_snapshot,
    prepare_manifest,
)
from app.time_store import TimeStore
from scripts.demo import create_examples
from tests.test_time_store import example as time_example
from tests.test_work_reports import example as report_example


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
            "seed-pilots",
            "verify-pilots",
            "seed-installed-time",
            "seed-installed-report",
            "verify-installed-time",
            "verify-installed-report",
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
        (directory / ".env").write_text(
            "DEMO_MODE=1\n"
            f"MEP_PILOT_TOKEN={secrets.token_urlsafe(36)}\n"
            "AI_PROVIDER=llama_cpp\n"
            "AI_BASE_URL=http://127.0.0.1:8080/v1\n"
            "AI_MODEL=synthetic-local\n"
            "AI_DAILY_CALL_LIMIT=5\n"
            'JSON_SOURCES={"bridge":"SYNTHETIC_INGRESS_KEY"}\n'
            f"SYNTHETIC_INGRESS_KEY={secrets.token_urlsafe(36)}\n",
            encoding="utf-8",
        )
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
    if args.action in {"seed-pilots", "verify-pilots"}:
        time_root = directory / "pilot-time" / "data"
        report_root = directory / "pilot-report" / "data"
        time_store = TimeStore(time_root / "time_tracking.sqlite3")
        report_store = ReportStore(report_root / "work_reports.sqlite3")
        catalog, context, result = time_example()
        refs, report_context, report_result = report_example()
        if args.action == "seed-pilots":
            batch = time_store.stage("installer-time", context, result, catalog)
            time_store.approve(batch, 0, catalog, actor="installer")
            draft = report_store.stage(
                "installer-report", report_context, report_result, refs
            )
            report_store.resolve(draft, 0, refs, actor="installer", approve=True)
            backup_time_store(time_store, time_root / "backup.sqlite3")
            backup_report_store(report_store, report_root / "backup.sqlite3")
            return
        assert time_store.approve(1, 0, catalog, actor="installer")[0].minutes == 25
        expected = report_store.render(1, refs)
        assert b"3 mm" in expected[1]
        recovered_time = TimeStore(
            restore_time_store(
                time_root / "backup.sqlite3", time_root / "restored.sqlite3"
            )
        )
        recovered_report = ReportStore(
            restore_report_store(
                report_root / "backup.sqlite3", report_root / "restored.sqlite3"
            )
        )
        assert recovered_time.approve(1, 0, catalog, actor="installer")[0].minutes == 25
        assert recovered_report.render(1, refs) == expected
        # A later verification must still use the original backup, not overwrite it.
        recovered_time.path.unlink()
        recovered_report.path.unlink()
        return
    if args.action in {"seed-installed-time", "verify-installed-time"}:
        store = TimeStore(directory / "data" / "time_tracking.sqlite3")
        catalog, context, result = time_example()
        if args.action.startswith("seed"):
            batch = store.stage("native-time", context, result, catalog)
            store.approve(batch, 0, catalog, actor="installer")
        else:
            assert store.approve(1, 0, catalog, actor="installer")[0].minutes == 25
        return
    if args.action in {"seed-installed-report", "verify-installed-report"}:
        reports = ReportStore(directory / "data" / "work_reports.sqlite3")
        catalog, context, result = report_example()
        if args.action.startswith("seed"):
            draft = reports.stage("native-report", context, result, catalog)
            reports.resolve(draft, 0, catalog, actor="installer", approve=True)
        else:
            assert b"3 mm" in reports.render(1, catalog)[1]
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
