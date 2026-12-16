"""Explicit supervised module composition; never started by the orders service."""

from dataclasses import dataclass

from app.issue_drafts import IssueDraftStore
from app.module_spec import (
    ORDERS,
    TIME_TRACKING,
    WORK_REPORTS,
    ModuleSpec,
    select_module,
)
from app.report_store import ReportStore
from app.settings import Settings
from app.time_catalog_coordinator import CatalogCoordinator
from app.time_queue import TimeQueue
from app.time_store import TimeStore


@dataclass(frozen=True)
class PilotPreflight:
    module: ModuleSpec
    fingerprint: str


@dataclass(frozen=True)
class TimePilot:
    catalogs: CatalogCoordinator
    store: TimeStore
    queue: TimeQueue
    drafts: IssueDraftStore


@dataclass(frozen=True)
class ReportPilot:
    catalogs: CatalogCoordinator
    store: ReportStore


def preflight_pilot(settings: Settings) -> PilotPreflight:
    """Check configuration and catalog without creating or migrating a database."""
    module = select_module(settings.module, allow_pilot=True)
    if module is ORDERS:
        raise ValueError("Select an explicit non-orders pilot module.")
    if (
        settings.demo is not True
        or settings.auto_accept is not False
        or settings.extra_instructions
        or settings.fallback
        or settings.output_format not in module.output_formats
    ):
        raise ValueError("Invalid supervised pilot configuration.")
    if not settings.data.is_dir() or settings.data.is_symlink():
        raise ValueError("Use an existing private pilot data directory.")
    for other in (ORDERS, TIME_TRACKING, WORK_REPORTS):
        if other is module:
            continue
        for suffix in ("", "-wal", "-shm", "-journal"):
            path = settings.data / (other.database_filename + suffix)
            if path.exists() or path.is_symlink():
                raise ValueError(
                    "Pilot directory contains an inactive module database."
                )
    root = settings.data / "catalog"
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Missing or invalid private pilot catalog directory.")
    catalogs = CatalogCoordinator(root)
    with catalogs.current() as snapshot:
        return PilotPreflight(module, snapshot.fingerprint)


def open_pilot(settings: Settings) -> TimePilot | ReportPilot:
    """Initialize just the selected store and share one catalog coordinator."""
    preflight = preflight_pilot(settings)
    catalogs = CatalogCoordinator(settings.data / "catalog")
    with catalogs.current(preflight.fingerprint):
        path = settings.data / preflight.module.database_filename
        if preflight.module is TIME_TRACKING:
            store = TimeStore(path)
            return TimePilot(catalogs, store, TimeQueue(store), IssueDraftStore(store))
        return ReportPilot(catalogs, ReportStore(path))
