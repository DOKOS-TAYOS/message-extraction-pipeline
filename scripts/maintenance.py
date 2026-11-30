"""Explicit maintenance commands. Online backup works while the app runs."""

import argparse
import os
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from app.settings import Settings
from app.store import Store
from scripts.secure_backup import encrypted_backup, integrity_check, restore_encrypted


def backup(source: Path, folder: Path) -> Path:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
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
    b = actions.add_parser("backup", help="Plain SQLite backup on a protected volume")
    b.add_argument("folder", type=Path)
    e = actions.add_parser("backup-encrypted", help="Optional age-encrypted backup")
    e.add_argument("folder", type=Path)
    e.add_argument("--recipient", required=True, help="Public age recipient")
    e.add_argument("--max-mib", type=int, default=128)
    r = actions.add_parser("restore-encrypted", help="Restore only to a new file")
    r.add_argument("source", type=Path)
    r.add_argument("target", type=Path)
    r.add_argument("--identity", type=Path, required=True)
    actions.add_parser("integrity-check")
    p = actions.add_parser("purge-text")
    p.add_argument("--days", type=int, required=True)
    args = parser.parse_args()
    path = args.data / "orders.sqlite3"
    if args.action != "restore-encrypted" and not path.is_file():
        parser.error("Database does not exist")
    try:
        if args.action == "backup":
            print(backup(path, args.folder))
        elif args.action == "backup-encrypted":
            print(encrypted_backup(path, args.folder, args.recipient, args.max_mib))
        elif args.action == "restore-encrypted":
            restore_encrypted(args.source, args.target, args.identity)
            print("Restored and checked a separate SQLite file.")
        elif args.action == "integrity-check":
            integrity_check(path)
            print("SQLite integrity check: ok")
        else:
            print(
                f"Purged message bodies: {purge_processed_text(Store(path), args.days)}"
            )
    except FileNotFoundError:
        parser.exit(
            1, "Required file or executable (age for encrypted backup) missing.\n"
        )
    except subprocess.CalledProcessError:
        parser.exit(1, "age failed; verify recipient/identity and input file.\n")
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
        # Do not print paths, database content or external process output.
        parser.exit(1, f"Maintenance failed ({type(exc).__name__}).\n")


if __name__ == "__main__":
    main()
