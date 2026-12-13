"""Offline catalog and authorization regressions."""

import shutil
from datetime import date
from pathlib import Path

import pytest

from app.time_catalog import load_time_catalog

FIXTURES = Path(__file__).parent / "fixtures" / "time_tracking"


def test_scope_is_exact_and_period_does_not_grant_or_remove_access() -> None:
    catalog = load_time_catalog(FIXTURES)
    assert [i.id for i in catalog.authorized_issues("bridge", "synthetic-a")] == [
        "QS-1",
        "MEET-2",
    ]
    assert [i.id for i in catalog.authorized_issues("whatsapp", "synthetic-a")] == [
        "MEET-1"
    ]
    assert catalog.authorized_issues("bridge", "synthetic-empty") == ()
    assert catalog.periods[0].start == date(2026, 12, 1)
    assert catalog.require_issue("bridge", "synthetic-a", "QS-1").aliases == (
        "report",
        "informe",
    )


@pytest.mark.parametrize(
    ("source", "sender"),
    [("other", "synthetic-a"), ("bridge", "Synthetic-a"), ("bridge", "U1")],
)
def test_unknown_identity_fails_closed(source: str, sender: str) -> None:
    with pytest.raises(PermissionError):
        load_time_catalog(FIXTURES).authorized_issues(source, sender)


@pytest.mark.parametrize("issue_id", ["MEET-1", "unknown"])
def test_proposed_issue_id_cannot_bypass_assignments(issue_id: str) -> None:
    with pytest.raises(PermissionError):
        load_time_catalog(FIXTURES).require_issue("bridge", "synthetic-a", issue_id)


@pytest.mark.parametrize(
    ("name", "extra"),
    [
        ("users", "U1\n"),
        ("bindings", "bridge,synthetic-a,U2\n"),
        ("bindings", "other,unknown,U9\n"),
        ("assignments", "U1,QS-1\n"),
        ("assignments", "U1,UNKNOWN\n"),
        ("epics", "E3,missing,Unknown\n"),
        ("periods", "S2,2026-12-31,2026-12-01\n"),
        ("issues", "X,P2,E1,S1,Title,Description,\n"),
        ("issues", "X,P1,E1,missing,Title,Description,\n"),
        ("issues", "X,P1,E1,S1,Title,Description\n"),
    ],
)
def test_invalid_catalog_rejected(tmp_path: Path, name: str, extra: str) -> None:
    directory = tmp_path / "catalog"
    shutil.copytree(FIXTURES, directory)
    with (directory / f"{name}.csv").open("a", encoding="utf-8") as stream:
        stream.write(extra)
    with pytest.raises(ValueError):
        load_time_catalog(directory)


def test_wrong_header_rejected(tmp_path: Path) -> None:
    directory = tmp_path / "catalog"
    shutil.copytree(FIXTURES, directory)
    (directory / "users.csv").write_text("name\nU1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid header"):
        load_time_catalog(directory)
