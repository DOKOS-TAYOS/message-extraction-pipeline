"""Load a complete, explicitly published time-catalog generation."""

import hashlib
import hmac
import json
from dataclasses import dataclass, field
from pathlib import Path

from app.time_catalog import (
    CATALOG_NAMES,
    TimeCatalog,
    parse_time_catalog,
    read_catalog_files,
)

MANIFEST_FILENAME = "catalog-manifest.json"
MAX_MANIFEST_BYTES = 4096


@dataclass(frozen=True)
class CatalogSnapshot:
    fingerprint: str
    catalog: TimeCatalog = field(repr=False)


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _manifest(files: dict[str, bytes]) -> bytes:
    payload = {
        "version": 1,
        "sha256": {name + ".csv": _digest(files[name]) for name in CATALOG_NAMES},
    }
    return (
        json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("ascii")


def prepare_manifest(directory: Path) -> bytes:
    """Prepare canonical bytes for a trusted publisher; do not write files."""
    files = read_catalog_files(directory)
    parse_time_catalog(files)
    return _manifest(files)


def _read_manifest(directory: Path) -> bytes:
    with (directory / MANIFEST_FILENAME).open("rb") as stream:
        manifest = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(manifest) > MAX_MANIFEST_BYTES:
        raise ValueError("Catalog manifest exceeds size limit.")
    return manifest


def load_time_snapshot(directory: Path) -> CatalogSnapshot:
    """Fail closed on missing, inconsistent or changing catalog generations."""
    manifest = _read_manifest(directory)
    files = read_catalog_files(directory)
    expected = _manifest(files)
    if not hmac.compare_digest(manifest, expected):
        raise ValueError("Catalog files do not match the published manifest.")
    catalog = parse_time_catalog(files)
    if not hmac.compare_digest(manifest, _read_manifest(directory)):
        raise ValueError("Catalog manifest changed during loading.")
    return CatalogSnapshot(_digest(manifest), catalog)
