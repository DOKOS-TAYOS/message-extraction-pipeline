"""Generation consistency and fail-closed catalog refresh."""

import shutil
from pathlib import Path

import pytest

from app import time_catalog_snapshot
from app.time_catalog_snapshot import (
    MANIFEST_FILENAME,
    load_time_snapshot,
    prepare_manifest,
)

FIXTURES = Path(__file__).parent / "fixtures" / "time_tracking"


def published(tmp_path: Path) -> Path:
    directory = tmp_path / "catalog"
    shutil.copytree(FIXTURES, directory)
    (directory / MANIFEST_FILENAME).write_bytes(prepare_manifest(directory))
    return directory


def test_publish_and_refresh_revocation(tmp_path: Path) -> None:
    directory = published(tmp_path)
    initial = load_time_snapshot(directory)
    assert initial == load_time_snapshot(directory)
    initial.catalog.require_issue("bridge", "synthetic-a", "QS-1")
    assignments = directory / "assignments.csv"
    original = assignments.read_text(encoding="utf-8")
    assert "U1,QS-1\n" in original
    assignments.write_text(original.replace("U1,QS-1\n", ""), encoding="utf-8")
    with pytest.raises(ValueError, match="published manifest"):
        load_time_snapshot(directory)
    (directory / MANIFEST_FILENAME).write_bytes(prepare_manifest(directory))
    current = load_time_snapshot(directory)
    assert current.fingerprint != initial.fingerprint
    with pytest.raises(PermissionError):
        current.catalog.require_issue("bridge", "synthetic-a", "QS-1")


def test_missing_manifest_or_file(tmp_path: Path) -> None:
    directory = published(tmp_path)
    (directory / MANIFEST_FILENAME).unlink()
    with pytest.raises(FileNotFoundError):
        load_time_snapshot(directory)
    (directory / MANIFEST_FILENAME).write_bytes(prepare_manifest(directory))
    (directory / "bindings.csv").unlink()
    with pytest.raises(FileNotFoundError):
        load_time_snapshot(directory)


def test_manifest_changed_during_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = published(tmp_path)
    manifest = (directory / MANIFEST_FILENAME).read_bytes()
    readings = iter((manifest, b"changed"))
    monkeypatch.setattr(
        time_catalog_snapshot, "_read_manifest", lambda _: next(readings)
    )
    with pytest.raises(ValueError, match="changed during loading"):
        load_time_snapshot(directory)


def test_invalid_catalog_cannot_be_published(tmp_path: Path) -> None:
    directory = published(tmp_path)
    (directory / "assignments.csv").write_text(
        "user_id,issue_id\nU1,unknown\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="assignment"):
        prepare_manifest(directory)
    with pytest.raises(ValueError, match="published manifest"):
        load_time_snapshot(directory)


def test_manifest_size_and_exact_format(tmp_path: Path) -> None:
    directory = published(tmp_path)
    manifest = directory / MANIFEST_FILENAME
    manifest.write_bytes(manifest.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="published manifest"):
        load_time_snapshot(directory)
    manifest.write_bytes(b"x" * (time_catalog_snapshot.MAX_MANIFEST_BYTES + 1))
    with pytest.raises(ValueError, match="size limit"):
        load_time_snapshot(directory)
