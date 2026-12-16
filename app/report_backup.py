"""Report snapshot using the checked, no-overwrite time backup mechanism."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from app.report_store import (
    APPLICATION_ID,
    SCHEMA_V1,
    SCHEMA_VERSION,
    ReportStore,
    _create,
    _identity,
    _schema,
)
from app.time_backup import SIDECARS, _copy


def _require_identity(db: sqlite3.Connection) -> None:
    application, version = _identity(db)
    if application != APPLICATION_ID or version not in (1, SCHEMA_VERSION):
        raise ValueError("Incompatible work report database.")


def _validate(db: sqlite3.Connection) -> None:
    _require_identity(db)
    with closing(sqlite3.connect(":memory:")) as expected:
        if _identity(db)[1] == 1:
            _create(expected, SCHEMA_V1)
        else:
            _create(expected)
        if _schema(db) != _schema(expected):
            raise ValueError("Incompatible work report schema.")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Report database integrity check failed.")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("Report database foreign key check failed.")


def backup_report_store(store: ReportStore, destination: Path) -> Path:
    return _copy(
        store.path, destination, require_identity=_require_identity, validate=_validate
    )


def restore_report_store(backup: Path, destination: Path) -> Path:
    if any(os.path.lexists(str(backup) + suffix) for suffix in SIDECARS):
        raise ValueError("Expected a standalone report database backup.")
    return _copy(
        backup, destination, require_identity=_require_identity, validate=_validate
    )
