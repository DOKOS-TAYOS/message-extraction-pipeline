"""Deterministic, scoped CSV snapshots of reviewed time entries."""

import csv
import io
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import timedelta

from app.time_catalog import TimeCatalog
from app.time_store import TimeStore

MAX_MATRIX_CELLS = 500_000
MAX_MATRIX_ISSUES = 2000


@dataclass(frozen=True)
class TimeExport:
    user_id: str
    period_id: str
    entry_count: int
    total_minutes: int
    entries_csv: bytes
    matrix_csv: bytes


def _safe_cell(value: str | int) -> str | int:
    """Protect spreadsheet text; numeric minute cells remain numeric."""
    if not isinstance(value, str):
        return value
    normalized = unicodedata.normalize("NFKC", value)
    stripped = normalized.lstrip()
    while stripped and unicodedata.category(stripped[0]) in {"Cc", "Cf"}:
        stripped = stripped[1:].lstrip()
    if stripped.startswith(("=", "+", "-", "@")) or any(
        unicodedata.category(char) in {"Cc", "Cf"} for char in value
    ):
        return "'" + value
    return value


def _csv(rows: list) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    writer.writerows([_safe_cell(cell) for cell in row] for row in rows)
    return stream.getvalue().encode("utf-8")


def export_period(
    store: TimeStore, catalog: TimeCatalog, source: str, sender: str, period_id: str
) -> TimeExport:
    """Return both CSVs from the same authorized snapshot; no files written."""
    user = catalog.user_for_sender(source, sender)
    period = next((p for p in catalog.periods if p.id == period_id), None)
    if period is None:
        raise ValueError("Unknown export period.")
    entries = store.approved_entries(catalog, source, sender, period.start, period.end)
    dates = tuple(
        period.start + timedelta(days=i)
        for i in range((period.end - period.start).days + 1)
    )
    by_issue = defaultdict(Counter)
    daily = Counter()
    normalized = [("entry_id", "user_id", "issue_id", "work_date", "minutes")]
    for entry in entries:
        normalized.append(
            (
                entry.id,
                entry.user_id,
                entry.issue_id,
                entry.work_date.isoformat(),
                entry.minutes,
            )
        )
        by_issue[entry.issue_id][entry.work_date] += entry.minutes
        daily[entry.work_date] += entry.minutes
    if (
        len(by_issue) > MAX_MATRIX_ISSUES
        or (len(by_issue) + 2) * (len(dates) + 7) > MAX_MATRIX_CELLS
    ):
        raise ValueError("Period matrix exceeds export limits.")
    issues = {issue.id: issue for issue in catalog.authorized_issues(source, sender)}
    projects = dict(catalog.projects)
    epics = {eid: title for eid, _, title in catalog.epics}
    matrix = [
        (
            "project_id",
            "project",
            "epic_id",
            "epic",
            "issue_id",
            "title",
            *(day.isoformat() for day in dates),
            "total_minutes",
        )
    ]
    for issue in sorted(
        (issues[iid] for iid in by_issue),
        key=lambda item: (item.project_id, item.epic_id, item.id),
    ):
        values = by_issue[issue.id]
        matrix.append(
            (
                issue.project_id,
                projects[issue.project_id],
                issue.epic_id,
                epics.get(issue.epic_id, ""),
                issue.id,
                issue.title,
                *(values[day] for day in dates),
                sum(values.values()),
            )
        )
    total = sum(daily.values())
    matrix.append(("", "", "", "", "", "TOTAL", *(daily[day] for day in dates), total))
    return TimeExport(
        user, period_id, len(entries), total, _csv(normalized), _csv(matrix)
    )
