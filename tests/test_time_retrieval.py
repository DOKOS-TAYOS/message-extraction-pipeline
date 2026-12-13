"""Synthetic retrieval tests; no model calls or order changes."""

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from app.time_catalog import load_time_catalog
from app.time_retrieval import MAX_CANDIDATES, retrieve_issues

FIXTURES = Path(__file__).parent / "fixtures" / "time_tracking"


def retrieve(text: str, **kwargs):
    return retrieve_issues(
        load_time_catalog(FIXTURES), "bridge", "synthetic-a", text, **kwargs
    )


def test_id_precedes_alias_and_active_period() -> None:
    result = retrieve("MEET-2 e informe", on_date=date(2026, 12, 13))
    assert [(c.issue.id, c.reason, c.active_period) for c in result] == [
        ("MEET-2", "id", False),
        ("QS-1", "alias", True),
    ]


def test_accent_and_case_normalized_alias() -> None:
    result = retrieve("INFORMÉ")
    assert result[0].issue.id == "QS-1"
    assert result[0].reason == "alias"


def test_fuzzy_alias_and_description() -> None:
    result = retrieve("Qualcom")
    assert result[0].issue.id == "MEET-2"
    assert result[0].reason == "text"
    assert retrieve("technical")[0].issue.id == "QS-1"


@pytest.mark.parametrize("text", ["Quantum Silicon", "Documentation"])
def test_hierarchy_only_is_a_candidate(text: str) -> None:
    result = retrieve(text)
    assert result[0].issue.id == "QS-1"
    assert result[0].reason == "hierarchy"


def test_same_sender_other_channel_has_other_scope() -> None:
    catalog = load_time_catalog(FIXTURES)
    result = retrieve_issues(catalog, "whatsapp", "synthetic-a", "Indra")
    assert [c.issue.id for c in result] == ["MEET-1"]
    assert retrieve("Indra MEET-1") == ()


def test_period_alone_and_unknown_id_do_not_create_candidates() -> None:
    assert retrieve("30 minutos", on_date=date(2026, 12, 13)) == ()
    assert retrieve("QS-10") == ()
    assert retrieve("QS-1.10") == ()
    assert retrieve("unrelated") == ()
    assert retrieve("QS-1.")[0].reason == "id"


def test_ties_retained_and_limit_applied() -> None:
    catalog = load_time_catalog(FIXTURES)
    template = catalog.issues[0]
    issues = tuple(replace(template, id=f"X-{i:02}") for i in range(30))
    catalog = replace(
        catalog,
        issues=tuple(reversed(issues)),
        assignments=frozenset(("U1", issue.id) for issue in issues),
    )
    result = retrieve_issues(catalog, "bridge", "synthetic-a", "informe")
    assert len(result) == MAX_CANDIDATES
    assert [c.issue.id for c in result] == [f"X-{i:02}" for i in range(25)]
    assert (
        retrieve_issues(catalog, "bridge", "synthetic-a", "informe", limit=1)
        == result[:1]
    )


def test_period_breaks_relevance_ties_only() -> None:
    catalog = load_time_catalog(FIXTURES)
    template = catalog.issues[0]
    issues = (
        replace(template, id="A", period_id="S0"),
        replace(template, id="B", period_id="S1"),
    )
    catalog = replace(
        catalog, issues=issues, assignments=frozenset({("U1", "A"), ("U1", "B")})
    )
    result = retrieve_issues(
        catalog, "bridge", "synthetic-a", "informe", on_date=date(2026, 12, 13)
    )
    assert [c.issue.id for c in result] == ["B", "A"]


@pytest.mark.parametrize("limit", [0, 26, True])
def test_invalid_limit_rejected(limit: int) -> None:
    with pytest.raises(ValueError, match="candidate limit"):
        retrieve("informe", limit=limit)


def test_query_bounds_and_unknown_sender() -> None:
    with pytest.raises(ValueError, match="query too long"):
        retrieve("x" * 4001)
    with pytest.raises(ValueError, match="Too many query terms"):
        retrieve(" ".join(f"word{i}" for i in range(257)))
    with pytest.raises(PermissionError):
        retrieve_issues(load_time_catalog(FIXTURES), "bridge", "unknown", "QS-1")
