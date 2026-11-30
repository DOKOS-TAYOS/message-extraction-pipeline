"""Optional age-encrypted SQLite snapshots; no plaintext staging file."""

import os
import sqlite3
import subprocess
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO


def check_database(db: sqlite3.Connection) -> None:
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise RuntimeError("SQLite integrity check failed")


def integrity_check(path: Path) -> None:
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        check_database(db)


def snapshot(source: Path, max_mib: int = 128) -> bytes:
    """Create a consistent, size-bounded snapshot of the live WAL database."""
    if not 1 <= max_mib <= 1024:
        raise ValueError("Snapshot memory limit must be between 1 and 1024 MiB")
    with (
        closing(
            sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
        ) as src,
        closing(sqlite3.connect(":memory:")) as dst,
    ):
        src.execute("BEGIN")
        size = (
            src.execute("PRAGMA page_count").fetchone()[0]
            * src.execute("PRAGMA page_size").fetchone()[0]
        )
        if size > max_mib * 1024**2:
            raise ValueError("Database exceeds configured snapshot size limit")
        src.backup(dst)
        check_database(dst)
        return dst.serialize()


@contextmanager
def private_output(target: Path) -> Iterator[BinaryIO]:
    """Never overwrite a file; discard ordinary failed writes."""
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def encrypted_backup(
    source: Path, folder: Path, recipient: str, max_mib: int = 128
) -> Path:
    if not recipient.startswith("age1"):
        raise ValueError("Use an age X25519 public recipient (age1...)")
    data = snapshot(source, max_mib)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = folder / f"orders-{stamp}.sqlite3.age"
    with private_output(target) as stream:
        subprocess.run(
            ["age", "--encrypt", "--recipient", recipient],
            input=data,
            stdout=stream,
            stderr=subprocess.DEVNULL,
            check=True,
        )
    return target


def restore_encrypted(source: Path, target: Path, identity: Path) -> None:
    """Decrypt only to a new file, then check it; never replace the live DB."""
    sidecars = [Path(str(target) + suffix) for suffix in ("-wal", "-shm", "-journal")]
    if (
        target.exists()
        or target.is_symlink()
        or any(p.exists() or p.is_symlink() for p in sidecars)
    ):
        raise FileExistsError("Restore requires a new target and no SQLite sidecars")
    with source.open("rb") as encrypted:
        with private_output(target) as stream:
            subprocess.run(
                ["age", "--decrypt", "--identity", str(identity)],
                stdin=encrypted,
                stdout=stream,
                stderr=subprocess.DEVNULL,
                check=True,
            )
    try:
        with closing(sqlite3.connect(target)) as db:
            check_database(db)
            db.execute("PRAGMA journal_mode=DELETE")
    except BaseException:
        target.unlink(missing_ok=True)
        for sidecar in sidecars:
            sidecar.unlink(missing_ok=True)
        raise
