"""Version 2.1 activity-local hints and a conservative candidate veto."""

import re
from dataclasses import dataclass, replace
from datetime import date

from pydantic import BaseModel

from app.pipeline import run_pipeline
from app.privacy import Masking
from app.providers import Provider, StructuredRequest
from app.time_catalog import Issue, TimeCatalog
from app.time_reference_extraction import (
    PROMPT as PROMPT_2_0,
)
from app.time_reference_extraction import (
    ReferenceExtraction,
    _ReferenceProvider,
    reference_table,
    restore_reference_extraction,
)
from app.time_retrieval import _exact_id, _normalize, _phrase_match
from app.time_task import TimeActivity, TimeContext, TimeExtraction, build_time_request
from app.time_validation import (
    _DURATION_IN_TEXT,
    _duration_matches,
    _unique_span,
    validate_time,
)

PROMPT_VERSION = "2.1-experimental"
PROMPT = (
    PROMPT_2_0
    + """For each activity, match its own words to the candidate,
not the position of the candidate in the list. activity_candidate_hints contains
optional exact lexical matches for individual duration references. Use a hint
only if it agrees with the activity evidence. A hint is not authorization or
proof of completed work. If the task is unclear or conflicting, use null.
"""
)

_CLAUSE_SEPARATOR = re.compile(r"[;\n\r]")
# Ignore the synthetic text of pseudonyms when matching lexical hints.
_PSEUDONYM = re.compile(r"\[PII_[A-Z]+_[a-f0-9]{32}\]")


def _clause_span(text: str, span: tuple[int, int]) -> tuple[int, int] | None:
    """Return a whole delimiter-bounded clause containing exactly one duration."""
    start = 0
    end = len(text)
    for match in _CLAUSE_SEPARATOR.finditer(text):
        if match.end() <= span[0]:
            start = match.end()
        elif match.start() >= span[1]:
            end = match.start()
            break
        else:
            return None
    if len(tuple(_DURATION_IN_TEXT.finditer(text[start:end]))) != 1:
        return None
    return start, end


def _strong_ids(text: str, issues: tuple[Issue, ...]) -> frozenset[str]:
    """Match existing exact IDs, aliases and titles; never fuzzy scores."""
    text = _PSEUDONYM.sub(" ", text)
    normalized = _normalize(text)
    return frozenset(
        issue.id
        for issue in issues
        if _exact_id(text, issue.id)
        or any(_phrase_match(normalized, alias) for alias in issue.aliases)
        or _phrase_match(normalized, issue.title)
    )


def _mentions_unassigned_id(text: str, unassigned_ids: frozenset[str]) -> bool:
    """Check exact local catalog IDs without projecting unassigned metadata."""
    text = _PSEUDONYM.sub(" ", text)
    # Match possible IDs once, rather than scanning the text per catalog row.
    # A trailing sentence period can also delimit an ID.
    for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9_.-]*", text):
        for identifier in (token, token.removesuffix(".")):
            if identifier in unassigned_ids and _exact_id(text, identifier):
                return True
    return False


def guard_candidate_assignments(
    extraction: TimeExtraction, context: TimeContext, catalog: TimeCatalog
) -> TimeExtraction:
    """Veto contradictory or ambiguous exact matches; never replace a candidate.

    This is a lexical consistency check, not a proof of semantic correctness.
    No strong match means the original supervised path remains unchanged.
    Call the unchanged validate_time after this function.
    """
    if catalog.user_for_sender(context.source, context.sender) != context.user_id:
        raise PermissionError("Time tracking identity has changed.")
    extraction = TimeExtraction.model_validate(extraction.model_dump())
    if extraction.intent != "log":
        return extraction
    issues = catalog.authorized_issues(context.source, context.sender)
    unassigned_ids = frozenset(
        issue.id
        for issue in catalog.issues
        if (context.user_id, issue.id) not in catalog.assignments
    )
    refs = dict(context.references)
    vetoes: list[TimeActivity] = []
    for activity in extraction.activities:
        selected = refs.get(activity.candidate)
        span = _unique_span(context.text, activity.evidence)
        if (
            selected is None
            or span is None
            or not _duration_matches(
                context.text, span, activity.duration_evidence, activity.minutes
            )
        ):
            continue  # preserve existing validation diagnostics
        clause = _clause_span(context.text, span)
        # Whole clauses catch deliberate omission of a contradictory task name.
        # In multi-duration clauses, avoid treating another activity as evidence.
        scope = clause or span
        scoped_text = context.text[scope[0] : scope[1]]
        strong = _strong_ids(scoped_text, issues)
        if (strong and strong != {selected}) or (
            selected not in unassigned_ids
            and _mentions_unassigned_id(scoped_text, unassigned_ids)
        ):
            # Existing unresolved_candidate validation/approval gate handles it.
            vetoes.append(activity)
    # Removing a row must not turn a rejected daily total into valid drafts.
    # Preserve the original all-or-nothing daily-limit failure and diagnostic.
    if (
        vetoes
        and "daily_minutes_exceeded"
        in validate_time(extraction, context, catalog).issues
    ):
        return extraction
    for activity in vetoes:
        activity.candidate = None
    return extraction


@dataclass
class _ActivityHintsProvider:
    provider: Provider
    context: TimeContext
    catalog: TimeCatalog

    def generate(
        self, model: str, request: StructuredRequest
    ) -> tuple[BaseModel, dict]:
        """Only project existing protected references, never catalog aliases."""
        issues = self.catalog.authorized_issues(
            self.context.source, self.context.sender
        )
        projected = request.data["candidates"]
        visible = {
            issue_id: item["reference"]
            for (_, issue_id), item in zip(
                self.context.references, projected, strict=True
            )
        }
        table = reference_table(request.data["message"])
        hints = []
        for duration in table.durations:
            scope = _clause_span(table.message, (duration.start, duration.end))
            if scope is None:
                continue
            strong = _strong_ids(table.message[scope[0] : scope[1]], issues)
            if len(strong) != 1:
                continue
            candidate = visible.get(next(iter(strong)))
            if candidate is not None:
                hints.append(
                    {"duration_ref": duration.reference, "candidate": candidate}
                )
        return self.provider.generate(
            model,
            replace(request, data={**request.data, "activity_candidate_hints": hints}),
        )


def extract_time_references_scoped(
    provider: Provider,
    model: str,
    catalog: TimeCatalog,
    source: str,
    sender: str,
    text: str,
    message_date: date,
) -> tuple[TimeContext, TimeExtraction, dict]:
    """Opt-in 2.1 extraction; caller must run validate_time before use."""
    context, request = build_time_request(catalog, source, sender, text, message_date)
    request = replace(
        request,
        instructions=PROMPT,
        schema=ReferenceExtraction,
        name="time_reference_extraction",
    )
    adapter = _ReferenceProvider(_ActivityHintsProvider(provider, context, catalog))

    def restore(result: BaseModel, masking: Masking) -> TimeExtraction:
        if adapter.table is None:
            raise RuntimeError("Missing protected reference table.")
        extraction = restore_reference_extraction(
            result, masking, adapter.table, message_date
        )
        return guard_candidate_assignments(extraction, context, catalog)

    result, usage = run_pipeline(adapter, model, request, restore, (sender,))
    return context, result, usage
