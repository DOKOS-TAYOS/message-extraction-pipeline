"""Explicit maintenance commands. SQLite online backup works while the app runs."""

import argparse
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from app.settings import Settings
from app.store import Store


def backup(source: Path, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"orders-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}.sqlite3"
    # Create private storage before SQLite writes any customer data.
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        with (
            closing(
                sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
            ) as src,
            closing(sqlite3.connect(target)) as dst,
        ):
            src.backup(dst)
            if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Backup integrity check failed")
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


def purge_processed_text(store: Store, days: int) -> int:
    return store.purge_processed_text(days)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Settings.from_env().data)
    actions = parser.add_subparsers(dest="action", required=True)
    b = actions.add_parser("backup")
    b.add_argument("folder", type=Path)
    p = actions.add_parser("purge-text")
    p.add_argument("--days", type=int, required=True)
    args = parser.parse_args()
    path = args.data / "orders.sqlite3"
    if not path.is_file():
        parser.error("Database does not exist")
    if args.action == "backup":
        print(backup(path, args.folder))
    else:
        print(f"Purged message bodies: {purge_processed_text(Store(path), args.days)}")


if __name__ == "__main__":
    main()
