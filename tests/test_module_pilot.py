"""Explicit module pilot selection and database isolation."""

import shutil
import sqlite3
from pathlib import Path

import pytest

from app.module_pilot import ReportPilot, TimePilot, open_pilot, preflight_pilot
from app.module_spec import ORDERS, TIME_TRACKING, WORK_REPORTS, ModuleSpec
from app.settings import Settings
from app.time_catalog_coordinator import CatalogCoordinator
from app.time_catalog_snapshot import (
    MANIFEST_FILENAME,
    load_time_snapshot,
    prepare_manifest,
)

FIXTURES = Path(__file__).parent / "fixtures" / "time_tracking"


def prepare(data: Path) -> None:
    root = data / "catalog"
    generation = root / "incoming"
    shutil.copytree(FIXTURES, generation)
    (generation / MANIFEST_FILENAME).write_bytes(prepare_manifest(generation))
    fingerprint = load_time_snapshot(generation).fingerprint
    generation.rename(root / fingerprint)
    CatalogCoordinator(root).publish(fingerprint, expected=None)


@pytest.mark.parametrize(
    ("module", "kind"), [(TIME_TRACKING, TimePilot), (WORK_REPORTS, ReportPilot)]
)
def test_selected_pilot_only(
    tmp_path: Path, module: ModuleSpec, kind: type[TimePilot] | type[ReportPilot]
) -> None:
    prepare(tmp_path)
    settings = Settings(
        data=tmp_path, module=module.identifier, output_format=module.output_formats[0]
    )
    assert preflight_pilot(settings).module is module
    assert not list(tmp_path.glob("*.sqlite3"))
    pilot = open_pilot(settings)
    assert isinstance(pilot, kind)
    assert {path.name for path in tmp_path.glob("*.sqlite3")} == {
        module.database_filename
    }
    with sqlite3.connect(pilot.store.path) as db:
        assert db.execute("PRAGMA application_id").fetchone()[0] == (
            module.database_application_id
        )
    with pilot.catalogs.current() as snapshot:
        assert snapshot.catalog.user_for_sender("bridge", "synthetic-a") == "U1"
    if isinstance(pilot, TimePilot):
        assert pilot.queue.store is pilot.store
        assert pilot.drafts.store is pilot.store
    assert isinstance(open_pilot(settings), kind)


def test_pilot_cannot_repurpose_orders_directory(tmp_path: Path) -> None:
    prepare(tmp_path)
    existing = tmp_path / ORDERS.database_filename
    existing.write_bytes(b"synthetic protected data")
    settings = Settings(data=tmp_path, module="time_tracking", output_format="csv")
    with pytest.raises(ValueError, match="inactive"):
        open_pilot(settings)
    assert existing.read_bytes() == b"synthetic protected data"
    assert not (tmp_path / TIME_TRACKING.database_filename).exists()


def test_explicit_config_and_service_still_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = tmp_path / "pilot.env"
    env.write_text("", encoding="utf-8")
    env.chmod(0o600)
    config = tmp_path / "pipeline.toml"
    config.write_text('[task]\nmodule = "work_reports"\n', encoding="utf-8")
    monkeypatch.setenv("MEP_ENV_FILE", str(env))
    monkeypatch.setenv("MEP_PIPELINE_FILE", str(config))
    monkeypatch.delenv("OUTPUT_FORMAT", raising=False)
    monkeypatch.delenv("TASK_INSTRUCTIONS_FILE", raising=False)
    with pytest.raises(ValueError, match="Unsupported module"):
        Settings.from_env()
    pilot = Settings.from_env(allow_pilot=True)
    assert pilot.module == "work_reports" and pilot.output_format == "json"
    with pytest.raises(ValueError, match="Unsupported module"):
        pilot.validate()


def test_invalid_pilot_does_not_open_database(tmp_path: Path) -> None:
    settings = Settings(data=tmp_path, module="work_reports", output_format="json")
    with pytest.raises(ValueError, match="catalog"):
        open_pilot(settings)
    prepare(tmp_path)
    with pytest.raises(ValueError, match="configuration"):
        open_pilot(
            Settings(
                data=tmp_path,
                module="work_reports",
                output_format="json",
                auto_accept=True,
            )
        )
    assert not list(tmp_path.glob("*.sqlite3"))
