"""Seed only the validated current catalog generation into a new private state."""

import hashlib
import os
import tempfile
from pathlib import Path

from app.time_catalog import CATALOG_NAMES, read_catalog_files
from app.time_catalog_coordinator import CatalogCoordinator
from app.time_catalog_snapshot import MANIFEST_FILENAME, prepare_manifest


def seed_catalog(source: Path, destination: Path) -> None:
    if destination.exists() or destination.is_symlink() or destination.is_junction():
        raise FileExistsError("Pilot catalog already exists.")
    if source.is_symlink() or source.is_junction():
        raise ValueError("Expected a normal catalog directory.")
    with CatalogCoordinator(source).current() as snapshot:
        directory = source / snapshot.fingerprint
        if directory.is_junction():
            raise ValueError("Expected a normal catalog generation.")
        for name in ("current",):
            if (source / name).is_symlink():
                raise ValueError("Unexpected catalog link.")
        for name in (*[f"{name}.csv" for name in CATALOG_NAMES], MANIFEST_FILENAME):
            if (directory / name).is_symlink():
                raise ValueError("Unexpected catalog link.")
        files = read_catalog_files(directory)
        with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
            root = Path(temp) / "catalog"
            generation = root / snapshot.fingerprint
            generation.mkdir(mode=0o700, parents=True)
            for name, content in files.items():
                (generation / f"{name}.csv").write_bytes(content)
            manifest = prepare_manifest(generation)
            if hashlib.sha256(manifest).hexdigest() != snapshot.fingerprint:
                raise ValueError("Catalog changed during installation.")
            (generation / MANIFEST_FILENAME).write_bytes(manifest)
            CatalogCoordinator(root).publish(snapshot.fingerprint, expected=None)
            os.rename(root, destination)
