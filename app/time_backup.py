"""Private, checked copies of the independent time-tracking database."""

import os
import sqlite3
import stat
import tempfile
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from app.security import private_file
from app.time_store import (
    TimeStore,
    _create_schema,
    _require_identity,
    _schema,
)

SIDECARS = ("-wal", "-shm", "-journal")


def _validate(db: sqlite3.Connection) -> None:
    _require_identity(db)
    with closing(sqlite3.connect(":memory:")) as expected:
        _create_schema(expected)
        if _schema(db) != _schema(expected):
            raise ValueError("Incompatible time tracking schema.")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Time database integrity check failed.")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("Time database foreign key check failed.")


def _require_unused(destination: Path) -> None:
    for suffix in ("", *SIDECARS):
        if os.path.lexists(str(destination) + suffix):
            raise FileExistsError("Time database destination already exists.")


def _copy(
    source: Path,
    destination: Path,
    *,
    require_identity: Callable[[sqlite3.Connection], None] = _require_identity,
    validate: Callable[[sqlite3.Connection], None] = _validate,
) -> Path:
    """Copy one SQLite snapshot to a new file in a trusted private directory."""
    if not stat.S_ISREG(source.lstat().st_mode):
        raise ValueError("Expected a regular time database file.")
    _require_unused(destination)
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        temporary = Path(directory) / "snapshot.sqlite3"
        private_file(temporary)
        with (
            closing(
                sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
            ) as original,
            closing(sqlite3.connect(temporary)) as target,
        ):
            original.execute("PRAGMA trusted_schema=OFF")
            original.execute("BEGIN")
            require_identity(original)
            deadline = time.monotonic() + 30

            def progress(status: int, remaining: int, total: int) -> None:
                if time.monotonic() > deadline:
                    raise TimeoutError("Time database backup exceeded its budget.")

            original.backup(target, pages=128, progress=progress)
            target.execute("PRAGMA trusted_schema=OFF")
            target.execute("PRAGMA journal_mode=DELETE")
            validate(target)
        with temporary.open("r+b") as stream:
            os.fsync(stream.fileno())
        _require_unused(destination)
        # Atomic no-overwrite publication on the same filesystem.
        os.link(temporary, destination)
    return destination


def backup_time_store(store: TimeStore, destination: Path) -> Path:
    """Create a private plaintext snapshot; external encryption is required."""
    return _copy(store.path, destination)


def restore_time_store(backup: Path, destination: Path) -> Path:
    """Validate and recover to a new path; never replace a running database."""
    if any(os.path.lexists(str(backup) + suffix) for suffix in SIDECARS):
        raise ValueError("Expected a standalone time database backup.")
    return _copy(backup, destination)
