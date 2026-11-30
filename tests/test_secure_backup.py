"""Exercise encrypted snapshot orchestration and a real age round trip in CI."""

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from app.store import Store
from scripts.secure_backup import (
    encrypted_backup,
    integrity_check,
    restore_encrypted,
    snapshot,
)


def test_snapshot_contains_consistent_database(tmp_path: Path) -> None:
    path = tmp_path / "source.sqlite3"
    store = Store(path)
    store.ingest([("id", "customer", "synthetic text", int(time.time()))])
    data = snapshot(path, max_mib=1)
    target = tmp_path / "snapshot.sqlite3"
    target.write_bytes(data)
    integrity_check(target)
    assert Store(target).list_rows("SELECT text FROM messages") == [
        {"text": "synthetic text"}
    ]
    with pytest.raises(ValueError):
        snapshot(path, max_mib=0)


def test_failed_encryption_removes_partial_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "source.sqlite3"
    Store(path)

    def fail(*args: object, **kwargs: object) -> None:
        raise subprocess.CalledProcessError(1, "age")

    monkeypatch.setattr("scripts.secure_backup.subprocess.run", fail)
    folder = tmp_path / "encrypted"
    with pytest.raises(subprocess.CalledProcessError):
        encrypted_backup(path, folder, "age1synthetic")
    assert not list(folder.iterdir())


@pytest.mark.skipif(
    not shutil.which("age") or not shutil.which("age-keygen"),
    reason="Optional age executable is not installed",
)
def test_real_encrypted_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "source.sqlite3"
    store = Store(path)
    store.ingest([("id", "customer", "synthetic marker", int(time.time()))])
    key = tmp_path / "identity.txt"
    subprocess.run(["age-keygen", "-o", str(key)], check=True, capture_output=True)
    recipient = subprocess.run(
        ["age-keygen", "-y", str(key)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    encrypted = encrypted_backup(path, tmp_path / "encrypted", recipient)
    assert encrypted.read_bytes().startswith(b"age-encryption.org/v1")
    assert b"synthetic marker" not in encrypted.read_bytes()
    restored = tmp_path / "restored.sqlite3"
    restore_encrypted(encrypted, restored, key)
    if os.name == "posix":
        assert restored.stat().st_mode & 0o777 == 0o600
        assert encrypted.stat().st_mode & 0o777 == 0o600
    assert Store(restored).list_rows("SELECT text FROM messages") == [
        {"text": "synthetic marker"}
    ]
    with pytest.raises(FileExistsError):
        restore_encrypted(encrypted, restored, key)
    bad = tmp_path / "tampered.age"
    bad.write_bytes(encrypted.read_bytes()[:-5])
    target = tmp_path / "bad.sqlite3"
    with pytest.raises(subprocess.CalledProcessError):
        restore_encrypted(bad, target, key)
    assert not target.exists()
