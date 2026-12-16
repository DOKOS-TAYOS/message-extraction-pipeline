"""Validated local time-tracking catalog and exact sender authorization."""

import csv
import io
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_SOURCE = re.compile(r"[A-Za-z0-9_-]{1,64}")
MAX_ROWS = 100_000
MAX_FILE_BYTES = 16_000_000
CATALOG_NAMES = (
    "assignments",
    "bindings",
    "epics",
    "issues",
    "periods",
    "projects",
    "users",
)


@dataclass(frozen=True)
class Period:
    id: str
    start: date
    end: date


@dataclass(frozen=True)
class Issue:
    id: str
    project_id: str
    epic_id: str
    period_id: str
    title: str
    description: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class TimeCatalog:
    users: frozenset[str]
    bindings: tuple[tuple[str, str, str], ...]
    projects: tuple[tuple[str, str], ...]
    epics: tuple[tuple[str, str, str], ...]
    periods: tuple[Period, ...]
    issues: tuple[Issue, ...]
    assignments: frozenset[tuple[str, str]]

    def user_for_sender(self, source: str, sender: str) -> str:
        """Resolve only a trusted, authenticated ingress identity."""
        user = next(
            (
                uid
                for channel, external, uid in self.bindings
                if channel == source and external == sender
            ),
            None,
        )
        if user is None:
            raise PermissionError("Sender is not authorized for time tracking.")
        return user

    def authorized_issues(self, source: str, sender: str) -> tuple[Issue, ...]:
        """Only exact authenticated ingress identities may see assigned issues."""
        user = self.user_for_sender(source, sender)
        return tuple(
            issue for issue in self.issues if (user, issue.id) in self.assignments
        )

    def require_issue(self, source: str, sender: str, issue_id: str) -> Issue:
        """Recheck a proposed ID locally; a model cannot grant access."""
        for issue in self.authorized_issues(source, sender):
            if issue.id == issue_id:
                return issue
        raise PermissionError("Issue is not authorized for this sender.")


def read_catalog_files(directory: Path) -> dict[str, bytes]:
    """Capture bounded bytes once; the manifest loader verifies consistency."""
    files = {}
    for name in CATALOG_NAMES:
        with (directory / f"{name}.csv").open("rb") as stream:
            content = stream.read(MAX_FILE_BYTES + 1)
        if len(content) > MAX_FILE_BYTES:
            raise ValueError(f"{name}: file too large")
        files[name] = content
    return files


def _rows(
    files: Mapping[str, bytes], name: str, fields: tuple[str, ...]
) -> list[tuple[str, ...]]:
    content = files[name]
    if len(content) > MAX_FILE_BYTES:
        raise ValueError(f"{name}: file too large")
    result = []
    with io.StringIO(content.decode("utf-8-sig"), newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != list(fields):
            raise ValueError(f"{name}: invalid header")
        for index, row in enumerate(reader, 2):
            if (
                len(result) >= MAX_ROWS
                or len(row) != len(fields)
                or any(
                    len(value) > 4000
                    or any(ord(char) < 32 or ord(char) == 127 for char in value)
                    for value in row
                )
            ):
                raise ValueError(f"{name}: invalid row {index}")
            result.append(tuple(row))
    return result


def _identifier(value: str) -> str:
    if not _ID.fullmatch(value):
        raise ValueError("Invalid catalog identifier.")
    return value


def _unique(values: list[tuple[str, ...]], name: str) -> set[str]:
    keys = {_identifier(row[0]) for row in values}
    if len(keys) != len(values):
        raise ValueError(f"{name}: duplicate identifier")
    return keys


def _date(value: str) -> date:
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Expected YYYY-MM-DD period date.")
    return parsed


def load_time_catalog(directory: Path) -> TimeCatalog:
    """Load static trusted fixtures; use a manifest for mutable catalogs."""
    return parse_time_catalog(read_catalog_files(directory))


def parse_time_catalog(files: Mapping[str, bytes]) -> TimeCatalog:
    """Validate the same captured bytes that a snapshot manifest authenticates."""
    if set(files) != set(CATALOG_NAMES):
        raise ValueError("Invalid catalog file set.")
    users = _rows(files, "users", ("user_id",))
    user_ids = _unique(users, "users")
    projects = _rows(files, "projects", ("project_id", "title"))
    project_ids = _unique(projects, "projects")
    epics = _rows(files, "epics", ("epic_id", "project_id", "title"))
    epic_ids = _unique(epics, "epics")
    if any(not title.strip() for _, title in projects):
        raise ValueError("Missing project title.")
    if any(pid not in project_ids or not title.strip() for _, pid, title in epics):
        raise ValueError("Invalid epic reference or title.")
    epic_projects = {eid: pid for eid, pid, _ in epics}
    period_rows = _rows(files, "periods", ("period_id", "start", "end"))
    period_ids = _unique(period_rows, "periods")
    periods = tuple(
        Period(pid, _date(start), _date(end)) for pid, start, end in period_rows
    )
    if any(period.start > period.end for period in periods):
        raise ValueError("Reversed period dates.")
    issue_rows = _rows(
        files,
        "issues",
        (
            "issue_id",
            "project_id",
            "epic_id",
            "period_id",
            "title",
            "description",
            "aliases",
        ),
    )
    issue_ids = _unique(issue_rows, "issues")
    issues = []
    for iid, pid, eid, period, title, description, aliases in issue_rows:
        if (
            pid not in project_ids
            or (eid and (eid not in epic_ids or epic_projects[eid] != pid))
            or (period and period not in period_ids)
            or not title.strip()
        ):
            raise ValueError("Invalid issue hierarchy, period or title.")
        issues.append(
            Issue(
                iid,
                pid,
                eid,
                period,
                title,
                description,
                tuple(alias.strip() for alias in aliases.split("|") if alias.strip()),
            )
        )
    bindings = _rows(files, "bindings", ("source", "sender", "user_id"))
    identities = {(source, sender) for source, sender, _ in bindings}
    if len(identities) != len(bindings) or any(
        not _SOURCE.fullmatch(source)
        or not sender.strip()
        or len(sender) > 512
        or uid not in user_ids
        for source, sender, uid in bindings
    ):
        raise ValueError("Invalid or duplicate sender binding.")
    assignments = _rows(files, "assignments", ("user_id", "issue_id"))
    assignment_set = frozenset(assignments)
    if len(assignment_set) != len(assignments) or any(
        uid not in user_ids or iid not in issue_ids for uid, iid in assignments
    ):
        raise ValueError("Invalid or duplicate issue assignment.")
    return TimeCatalog(
        frozenset(user_ids),
        tuple(bindings),
        tuple(projects),
        tuple(epics),
        periods,
        tuple(issues),
        assignment_set,
    )
