"""Approved-only, authorized and reproducible period CSV exports."""

import csv
import io
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from app import time_export, time_store
from app.time_catalog import load_time_catalog
from app.time_export import _safe_cell, export_period
from app.time_store import TimeStore
from app.time_task import TimeExtraction, build_time_request

FIXTURES = Path(__file__).parent / "fixtures" / "time_tracking"
DAY = date(2026, 12, 13)


def stage(store, catalog, mid, issue="QS-1", minutes=25, day=DAY, source="bridge"):
    text = f"Hoy {minutes} minutos {issue}"
    context, _ = build_time_request(catalog, source, "synthetic-a", text, day)
    ref = next(ref for ref, iid in context.references if iid == issue)
    result = TimeExtraction.model_validate(
        {
            "intent": "log",
            "activities": [
                {
                    "candidate": ref,
                    "minutes": minutes,
                    "work_date": day.isoformat(),
                    "date_evidence": "Hoy",
                    "duration_evidence": f"{minutes} minutos",
                    "evidence": f"{minutes} minutos {issue}",
                }
            ],
        }
    )
    return store.stage(mid, context, result, catalog)


def rows(payload):
    return list(csv.reader(io.StringIO(payload.decode("utf-8"), newline="")))


def test_approved_scope_period_and_totals(tmp_path: Path) -> None:
    catalog = load_time_catalog(FIXTURES)
    store = TimeStore(tmp_path / "time.sqlite3")
    first = stage(store, catalog, "a", day=date(2026, 12, 1))
    second = stage(store, catalog, "b", minutes=35, day=date(2026, 12, 14))
    third = stage(store, catalog, "c", issue="MEET-2", minutes=40)
    other = stage(store, catalog, "d", issue="MEET-1", source="whatsapp")
    historical = stage(store, catalog, "e", issue="MEET-2", day=date(2026, 11, 30))
    stage(store, catalog, "pending")
    rejected = stage(store, catalog, "rejected")
    store.reject(rejected, 0, actor="operator")
    for batch in (first, second, other, historical):
        store.approve(batch, 0, catalog, actor="operator")
    store.approve(
        third, 0, catalog, actor="operator", accepted_warnings=("outside_period",)
    )
    result = export_period(store, catalog, "bridge", "synthetic-a", "S1")
    assert result.entry_count == 3 and result.total_minutes == 100
    assert result == export_period(store, catalog, "bridge", "synthetic-a", "S1")
    normalized = rows(result.entries_csv)
    assert [row[2:] for row in normalized[1:]] == [
        ["QS-1", "2026-12-01", "25"],
        ["MEET-2", "2026-12-13", "40"],
        ["QS-1", "2026-12-14", "35"],
    ]
    matrix = rows(result.matrix_csv)
    assert matrix[0][6] == "2026-12-01" and matrix[0][-2] == "2026-12-14"
    assert [row[-1] for row in matrix[1:]] == ["60", "40", "100"]
    assert sum(map(int, matrix[-1][6:-1])) == result.total_minutes
    assert "MEET-1" not in result.matrix_csv.decode()
    other_export = export_period(store, catalog, "whatsapp", "synthetic-a", "S1")
    historical_export = export_period(store, catalog, "bridge", "synthetic-a", "S0")
    assert other_export.total_minutes == historical_export.total_minutes == 25
    assert b"synthetic-a" not in result.entries_csv + result.matrix_csv


def test_revoked_scope_fails_closed(tmp_path: Path) -> None:
    catalog = load_time_catalog(FIXTURES)
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = stage(store, catalog, "a")
    store.approve(batch, 0, catalog, actor="operator")
    revoked = replace(catalog, assignments=frozenset({("U2", "MEET-1")}))
    with pytest.raises(PermissionError, match="no-longer-authorized"):
        export_period(store, revoked, "bridge", "synthetic-a", "S1")
    with pytest.raises(PermissionError):
        export_period(store, catalog, "bridge", "unknown", "S1")
    empty = export_period(store, catalog, "bridge", "synthetic-empty", "S1")
    assert empty.entry_count == empty.total_minutes == 0
    assert len(rows(empty.entries_csv)) == 1
    assert rows(empty.matrix_csv)[-1][-1] == "0"


@pytest.mark.parametrize(
    "value", ["=1+1", "+1", "-1", "@SUM(A1)", "  =1", "\ttext", "\u200b＝1"]
)
def test_formula_text_is_neutralized(value: str) -> None:
    assert _safe_cell(value) == "'" + value
    assert _safe_cell(25) == 25


def test_catalog_labels_escaped_in_actual_matrix(tmp_path: Path) -> None:
    catalog = load_time_catalog(FIXTURES)
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = stage(store, catalog, "a")
    store.approve(batch, 0, catalog, actor="operator")
    catalog = replace(
        catalog,
        projects=(("P1", '=1+1,"test"'), ("P2", "Meetings")),
        epics=(("E1", "P1", " @SUM(A1)"), ("E2", "P2", "Meetings")),
    )
    result = export_period(store, catalog, "bridge", "synthetic-a", "S1")
    row = rows(result.matrix_csv)[1]
    assert row[1] == '\'=1+1,"test"' and row[3] == "' @SUM(A1)"
    assert row[-1] == "25"


def test_export_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    catalog = load_time_catalog(FIXTURES)
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = stage(store, catalog, "a")
    store.approve(batch, 0, catalog, actor="operator")
    with pytest.raises(ValueError, match="Unknown export period"):
        export_period(store, catalog, "bridge", "synthetic-a", "missing")
    with pytest.raises(ValueError, match="date range"):
        store.approved_entries(catalog, "bridge", "synthetic-a", date(2025, 1, 1), DAY)
    monkeypatch.setattr(time_export, "MAX_MATRIX_CELLS", 1)
    with pytest.raises(ValueError, match="matrix exceeds"):
        export_period(store, catalog, "bridge", "synthetic-a", "S1")
    monkeypatch.setattr(time_store, "MAX_EXPORT_ENTRIES", 0)
    with pytest.raises(ValueError, match="Too many"):
        export_period(store, catalog, "bridge", "synthetic-a", "S1")


def test_rebound_sender_cannot_export_old_user_rows(tmp_path: Path) -> None:
    catalog = load_time_catalog(FIXTURES)
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = stage(store, catalog, "a")
    store.approve(batch, 0, catalog, actor="operator")
    rebound = replace(catalog, bindings=(("bridge", "synthetic-a", "U2"),))
    result = export_period(store, rebound, "bridge", "synthetic-a", "S1")
    assert result.user_id == "U2"
    assert result.entry_count == result.total_minutes == 0


def test_exports_follow_corrections_and_voids(tmp_path: Path) -> None:
    catalog = load_time_catalog(FIXTURES)
    store = TimeStore(tmp_path / "time.sqlite3")
    batch = stage(store, catalog, "a")
    entry = store.approve(batch, 0, catalog, actor="operator")[0]
    store.correct_entry(
        entry.id,
        0,
        catalog,
        actor="operator",
        reason="Synthetic date correction",
        issue_id="MEET-2",
        work_date=date(2026, 11, 30),
        minutes=35,
    )
    current = export_period(store, catalog, "bridge", "synthetic-a", "S1")
    historical = export_period(store, catalog, "bridge", "synthetic-a", "S0")
    assert current.total_minutes == 0
    assert historical.total_minutes == 35
    assert rows(historical.entries_csv)[1] == [
        str(entry.id),
        "U1",
        "MEET-2",
        "2026-11-30",
        "35",
    ]
    assert rows(historical.matrix_csv)[-1][-1] == "35"
    store.correct_entry(
        entry.id,
        1,
        catalog,
        actor="operator",
        reason="Synthetic void",
        issue_id=None,
        work_date=None,
        minutes=None,
    )
    assert (
        export_period(store, catalog, "bridge", "synthetic-a", "S0").total_minutes == 0
    )
