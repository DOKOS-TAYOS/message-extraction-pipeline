"""Installer catalog seeding copies only one verified generation."""

from pathlib import Path

import pytest

from app.install_catalog import seed_catalog
from app.time_catalog_coordinator import CatalogCoordinator
from tests.test_module_pilot import prepare


def test_seed_catalog_exact_generation(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    prepare(source)
    target = tmp_path / "catalog"
    with CatalogCoordinator(source / "catalog").current() as snapshot:
        expected = snapshot.fingerprint
    (source / "catalog" / "extra.txt").write_text("not copied", encoding="utf-8")
    seed_catalog(source / "catalog", target)
    with CatalogCoordinator(target).current() as snapshot:
        assert snapshot.fingerprint == expected
    assert {path.name for path in target.iterdir()} == {"current", expected}
    with pytest.raises(FileExistsError):
        seed_catalog(source / "catalog", target)
