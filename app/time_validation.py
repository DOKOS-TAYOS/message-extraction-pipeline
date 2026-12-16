"""Conservative local validation for time drafts, never automatic approval."""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.time_catalog import TimeCatalog
from app.time_task import TimeContext, TimeExtraction

_NUMBER = r"[0-9]{1,4}(?:[.,][0-9]{1,2})?"
_HOURS = r"(?:horas?|hours?|h)"
_MINUTES = r"(?:minutos?|minutes?|mins?|m)"
_DURATION = re.compile(
    rf"(?P<hours>{_NUMBER})\s*{_HOURS}"
    rf"(?:\s*(?:y|and)?\s*(?P<extra>[0-9]{{1,2}})\s*{_MINUTES})?"
    rf"|(?P<minutes>[0-9]{{1,4}})\s*{_MINUTES}",
    re.IGNORECASE,
)
# These boundaries reject a duration cut out of another numeric token.
_DURATION_IN_TEXT = re.compile(
    rf"(?<![\w.,+\-−/])(?:{_DURATION.pattern})(?![\w]|[.,]\d)", re.IGNORECASE
)


@dataclass(frozen=True)
class TimeDraft:
    issue_id: str
    work_date: date
    minutes: int
    evidence: str


@dataclass(frozen=True)
class TimeValidation:
    drafts: tuple[TimeDraft, ...]
    issues: tuple[str, ...]
    # All drafts, including fully supported ones, need an operator.
    requires_review: bool = True


def parse_minutes(value: str) -> int | None:
    match = _DURATION.fullmatch(value.strip())
    if not match:
        return None
    if match["minutes"]:
        total = Decimal(match["minutes"])
    else:
        hours = Decimal(match["hours"].replace(",", "."))
        extra = int(match["extra"] or 0)
        if extra >= 60 or (match["extra"] and hours != hours.to_integral_value()):
            return None
        total = hours * 60 + extra
    if not 1 <= total <= 1440 or total != total.to_integral_value():
        return None
    return int(total)


def resolve_date(value: str, message_date: date) -> date | None:
    normalized = value.casefold()
    if normalized in {"hoy", "today"}:
        return message_date
    if normalized in {"ayer", "yesterday"}:
        return message_date - timedelta(days=1) if message_date > date.min else None
    try:
        resolved = date.fromisoformat(value)
    except ValueError:
        return None
    return resolved if resolved.isoformat() == value else None


def _unique_span(text: str, evidence: str) -> tuple[int, int] | None:
    if not evidence:
        return None
    start = text.find(evidence)
    if start < 0 or text.find(evidence, start + 1) >= 0:
        return None
    return start, start + len(evidence)


def _duration_matches(
    text: str, span: tuple[int, int], duration: str | None, minutes: int | None
) -> bool:
    if duration is None or minutes is None or parse_minutes(duration) != minutes:
        return False
    matches = [
        match
        for match in _DURATION_IN_TEXT.finditer(text)
        if match.start() < span[1] and span[0] < match.end()
    ]
    if len(matches) != 1:
        return False
    match = matches[0]
    # Check the whole message, not a possibly truncated model quote.
    prefix = text[: match.start()].rstrip()
    if prefix.endswith(("-", "−", "+", "/")) or re.search(
        r"\d\s*(?:a|to|–|—)$", prefix, re.IGNORECASE
    ):
        return False
    return (
        span[0] <= match.start()
        and match.end() <= span[1]
        and match.group() == duration
    )


def _date_is_quoted(
    text: str, evidence: str, span: tuple[int, int] | None = None
) -> bool:
    if not evidence:
        return False
    pattern = r"(?<![\w/-])" + re.escape(evidence) + r"(?![\w/-])"
    matches = list(re.finditer(pattern, text))
    if span is None:
        return len(matches) == 1

    scoped_matches = [
        match
        for match in matches
        if span[0] <= match.start() and match.end() <= span[1]
    ]
    if scoped_matches:
        if len(scoped_matches) != 1:
            return False
        date_markers = [
            marker
            for marker in _DATE_MARKER.finditer(text)
            if span[0] <= marker.start() and marker.end() <= span[1]
        ]
        return (
            len(date_markers) == 1
            and date_markers[0].span() == scoped_matches[0].span()
        )

    # A sole explicit date may apply to several activities even when its quote
    # is outside a later activity's evidence span.
    return len(matches) == 1 and sum(1 for _ in _DATE_MARKER.finditer(text)) == 1


_DATE_MARKER = re.compile(
    r"\b(?:hoy|ayer|anteayer|mañana|today|yesterday|tomorrow|lunes|martes|"
    r"miércoles|jueves|viernes|sábado|domingo|monday|tuesday|wednesday|"
    r"thursday|friday|saturday|sunday|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2})\b",
    re.IGNORECASE,
)


def validate_time(
    result: TimeExtraction, context: TimeContext, catalog: TimeCatalog
) -> TimeValidation:
    """Reauthorize the exact scope; discard unsupported rows with stable codes."""
    if catalog.user_for_sender(context.source, context.sender) != context.user_id:
        raise PermissionError("Time tracking identity has changed.")
    result = TimeExtraction.model_validate(result.model_dump())
    if result.intent != "log":
        return TimeValidation((), (f"intent_{result.intent}",))
    if not result.activities:
        return TimeValidation((), ("no_activities",))
    refs = dict(context.references)
    periods = {period.id: period for period in catalog.periods}
    drafts = []
    issues = []
    spans = []
    accepted_spans = []
    for activity in result.activities:
        span = _unique_span(context.text, activity.evidence)
        if span is None:
            issues.append("invalid_activity_evidence")
            continue
        if any(span[0] < end and start < span[1] for start, end in spans):
            issues.append("overlapping_evidence")
            continue
        spans.append(span)
        if not _duration_matches(
            context.text, span, activity.duration_evidence, activity.minutes
        ):
            issues.append("invalid_duration_evidence")
            continue
        issue_id = refs.get(activity.candidate)
        if issue_id is None:
            issues.append("unresolved_candidate")
            continue
        try:
            issue = catalog.require_issue(context.source, context.sender, issue_id)
        except PermissionError:
            issues.append("unauthorized_candidate")
            continue
        if activity.date_evidence is None and activity.work_date is None:
            if _DATE_MARKER.search(context.text):
                issues.append("missing_date_evidence")
                continue
            work_date = context.message_date
            issues.append("implicit_date")
        else:
            if activity.date_evidence is None or not _date_is_quoted(
                context.text, activity.date_evidence, span
            ):
                issues.append("invalid_date_evidence")
                continue
            work_date = resolve_date(activity.date_evidence, context.message_date)
            if work_date is None or activity.work_date != work_date.isoformat():
                issues.append("invalid_date_evidence")
                continue
        if work_date > context.message_date:
            issues.append("future_date")
            continue
        period = periods.get(issue.period_id)
        if period is not None and not period.start <= work_date <= period.end:
            issues.append("outside_period")
        drafts.append(
            TimeDraft(issue_id, work_date, activity.minutes, activity.evidence)
        )
        accepted_spans.append(span)
    if any(
        not any(start <= m.start() and m.end() <= end for start, end in accepted_spans)
        for m in _DURATION_IN_TEXT.finditer(context.text)
    ):
        issues.append("uncovered_duration")
    # A daily total above 24 hours cannot be valid, even across different issues.
    totals: dict[date, int] = {}
    for draft in drafts:
        totals[draft.work_date] = totals.get(draft.work_date, 0) + draft.minutes
    if any(total > 1440 for total in totals.values()):
        issues.append("daily_minutes_exceeded")
        drafts = []
    return TimeValidation(tuple(drafts), tuple(dict.fromkeys(issues)))
