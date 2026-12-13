"""Bounded local retrieval; ranking never grants authorization or approval."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from heapq import nsmallest

from rapidfuzz import fuzz, process

from app.time_catalog import Issue, TimeCatalog

MAX_CANDIDATES = 25
MAX_QUERY_CHARS = 4000
MAX_QUERY_TERMS = 256
_STOP_WORDS = frozenset(
    "the and for with from of in on to a an el la los las un una unos unas "
    "de del al en por para con sin que y o he hoy ayer minutos minuto horas "
    "hora minutes minute hours hour".split()
)


def _normalize(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in folded if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", plain))


def _terms(text: str) -> set[str]:
    return {
        word
        for word in _normalize(text).split()
        if len(word) >= 3 and not word.isdecimal() and word not in _STOP_WORDS
    }


def _phrase_match(text: str, phrase: str) -> bool:
    normalized = _normalize(phrase)
    return bool(_terms(phrase)) and f" {normalized} " in f" {text} "


def _exact_id(text: str, identifier: str) -> bool:
    pattern = r"(?<![\w.-])" + re.escape(identifier) + r"(?![\w-]|\.[\w.-])"
    return bool(re.search(pattern, text))


def _similarity(text: str, query: tuple[str, ...]) -> int:
    terms = _terms(text)
    if not terms:
        return 0
    if terms.intersection(query):
        return 100
    best = 0
    for term in terms:
        if len(term) < 4:
            continue
        match = process.extractOne(term, query, scorer=fuzz.ratio, score_cutoff=85)
        if match:
            best = max(best, int(match[1]))
    return best


@dataclass(frozen=True)
class Candidate:
    issue: Issue
    reason: str
    relevance: int
    hierarchy: int
    active_period: bool


def retrieve_issues(
    catalog: TimeCatalog,
    source: str,
    sender: str,
    text: str,
    *,
    on_date: date | None = None,
    limit: int = MAX_CANDIDATES,
) -> tuple[Candidate, ...]:
    """Return local ranked suggestions, not resolved IDs or model confidence."""
    authorized = catalog.authorized_issues(source, sender)
    if type(limit) is not int or not 1 <= limit <= MAX_CANDIDATES:
        raise ValueError("Invalid candidate limit.")
    if len(text) > MAX_QUERY_CHARS:
        raise ValueError("Time tracking query too long.")
    query = tuple(sorted(_terms(text)))
    if len(query) > MAX_QUERY_TERMS:
        raise ValueError("Too many query terms.")
    normalized = _normalize(text)
    projects = dict(catalog.projects)
    epics = {eid: title for eid, _, title in catalog.epics}
    periods = {period.id: period for period in catalog.periods}

    def candidates():
        for issue in authorized:
            project = projects[issue.project_id]
            epic = epics.get(issue.epic_id, "")
            hierarchy = max(_similarity(project, query), _similarity(epic, query))
            if _exact_id(text, issue.id):
                tier, score, reason = 5, 100, "id"
            elif any(_phrase_match(normalized, alias) for alias in issue.aliases):
                tier, score, reason = 4, 100, "alias"
            elif _phrase_match(normalized, issue.title):
                tier, score, reason = 3, 100, "title"
            else:
                score = max(
                    _similarity(issue.title, query),
                    _similarity(issue.description, query),
                    *(_similarity(alias, query) for alias in issue.aliases),
                )
                if score:
                    tier, reason = 2, "text"
                elif hierarchy:
                    tier, score, reason = 1, hierarchy, "hierarchy"
                else:
                    continue
            period = periods.get(issue.period_id)
            active = bool(
                on_date is not None
                and period is not None
                and period.start <= on_date <= period.end
            )
            yield (
                (-tier, -score, -hierarchy, -int(active), issue.id),
                Candidate(issue, reason, score, hierarchy, active),
            )

    ranked = nsmallest(limit, candidates(), key=lambda x: x[0])
    return tuple(candidate for _, candidate in ranked)
