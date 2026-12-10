"""Synthetic tests for the evaluation-only agreement report."""

import csv
from pathlib import Path

import pytest

from app.audio_agreement import needs_contrast
from scripts.audio_model_agreement import (
    agreement_tokens,
    compare,
    policy_summary,
    reference_summary,
    report,
)


def row(text: str, status: str = "ok") -> dict:
    return {"hypothesis": text, "status": status}


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("1 / 2 litros", "1⁄2 litros"),
        ("1: 30 horas", "1:30 horas"),
        ("−2 unidades", "-2 unidades"),
        ("Pedido: 2 cajas", "Pedido 2 cajas"),
        ("2 botellas y 1 caja", "dos botellas y una caja"),
        ("22 cajas", "veintidos cajas"),
        ("dieciséis tomates", "dieciseis tomates"),
        ("1,25 litros", "uno coma veinticinco litros"),
        ("1,75 litros", "uno coma setenta y cinco litros"),
        ("45 minutos no, 30 minutos", "cuarenta y cinco minutos no, treinta minutos"),
    ],
)
def test_explicit_number_equivalence(left: str, right: str) -> None:
    assert agreement_tokens(left) == agreement_tokens(right)
    result = compare(row(left), row(right))
    assert result["status"] == "lexical_agreement"
    assert result["requires_review"] is True


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("veintidos cajas", "veintitres cajas"),
        ("dieciseis tomates", "diecisiete tomates"),
        ("1/2 litros", "1 2 litros"),
        ("1:30 horas", "1 30 horas"),
        ("−2 unidades", "2 unidades"),
        ("1 / 2 litros", "1 2 litros"),
        ("1⁄2 litros", "1 2 litros"),
        ("1,25 litros", "1,75 litros"),
        ("uno coma veinticinco litros", "uno veinticinco litros"),
        ("45 no, 30 minutos", "45 minutos"),
        ("5 cajas de manzanas", "5 kilos de manzanas"),
        ("no entregar dos cajas", "entregar dos cajas"),
        ("-2 unidades", "2 unidades"),
        ("dos unidades", "dos cajas"),
    ],
)
def test_critical_disagreement(left: str, right: str) -> None:
    result = compare(row(left), row(right))
    assert result["status"] == "disagreement"
    assert result["critical_hint"] is True
    assert result["requires_review"] is True


def test_other_disagreement_and_failures() -> None:
    assert compare(row("informe Alba"), row("informe Alma"))["status"] == "disagreement"
    assert compare(row("informe Alba"), None)["status"] == "unavailable"
    assert compare(row("informe Alba"), row("", "timeout"))["status"] == "unavailable"
    assert compare(row(""), row(""))["status"] == "unavailable"
    assert compare(row("voz " * 2001), row("voz"))["status"] == "unavailable"


def test_grouping_and_duplicate_detection(tmp_path: Path) -> None:
    path = tmp_path / "detail.csv"
    fields = [
        "id",
        "model",
        "profile",
        "condition",
        "status",
        "hypothesis",
        "elapsed_seconds",
    ]
    rows = [
        ["A", "primary", "raw", "original", "ok", "dos cajas", 1],
        ["A", "alternate", "raw", "original", "ok", "2 cajas", 2],
        ["A", "primary", "raw", "quiet", "ok", "dos cajas", 3],
    ]
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(fields)
        writer.writerows(rows)
    result = report(path, "primary", "alternate")
    assert [item["status"] for item in result] == ["lexical_agreement", "unavailable"]
    assert result[0]["sum_elapsed_seconds"] == 3
    assert policy_summary(result)["risk_selected"] == 2
    with path.open("a", newline="", encoding="utf-8") as file:
        csv.writer(file).writerow(rows[0])
    with pytest.raises(ValueError, match="Duplicate"):
        report(path, "primary", "alternate")


@pytest.mark.parametrize(
    "text", ["un kg", "cien tomates", "mil euros", "corrijo el pedido", "anula eso"]
)
def test_risk_escalates_abbreviations_and_large_cardinals(text: str) -> None:
    assert needs_contrast(text)


def test_large_cardinal_difference_is_critical_without_guessing_equivalence() -> None:
    result = compare(row("cien tomates"), row("mil tomates"))
    assert result["status"] == "disagreement"
    assert result["critical_hint"] is True


@pytest.mark.parametrize(
    "text",
    [
        "entrega leche",
        "quiero manzanas",
        "apunta desarrollo",
        "reunión con Alba",
        "factura de hoy",
        "dieciseis tomates",
    ],
)
def test_risk_escalates_business_context_without_units(text: str) -> None:
    assert needs_contrast(text)


def test_policy_replay_reports_critical_misses_and_unknowns(tmp_path: Path) -> None:
    path = tmp_path / "policy.csv"
    pairs = [
        ("A", "entrega leche", "no entrega dos cajas de leche", "ok"),
        ("B", "leche", "dos cajas de leche", "ok"),
        ("C", "Buenos días", "Buenos días", "ok"),
        ("D", "Hola", "", "timeout"),
    ]
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(
            [
                "id",
                "model",
                "profile",
                "condition",
                "status",
                "hypothesis",
                "elapsed_seconds",
            ]
        )
        for name, primary, alternate, status in pairs:
            writer.writerow([name, "p", "raw", "original", "ok", primary, 1])
            writer.writerow([name, "a", "raw", "original", status, alternate, 2])
    assert policy_summary(report(path, "p", "a")) == {
        "eligible_primaries": 4,
        "risk_selected": 1,
        "risk_skipped": 3,
        "critical_disagreements": 2,
        "critical_disagreements_missed": 1,
        "all_disagreements_missed": 1,
        "skipped_unavailable_comparisons": 1,
        "estimated_alternate_seconds_saved": 6,
    }


def test_reference_replay_detects_shared_critical_errors(tmp_path: Path) -> None:
    path = tmp_path / "reference.csv"
    pairs = [
        ("A", "dos cajas", "tres cajas", "tres cajas"),
        ("B", "dos cajas", "dos cajas", "tres cajas"),
        ("C", "dos cajas de leche", "leche", "dos cajas de leche"),
    ]
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(
            [
                "id",
                "model",
                "profile",
                "condition",
                "status",
                "hypothesis",
                "reference",
                "elapsed_seconds",
            ]
        )
        for name, reference, primary, alternate in pairs:
            writer.writerow([name, "p", "raw", "original", "ok", primary, reference, 1])
            writer.writerow(
                [name, "a", "raw", "original", "ok", alternate, reference, 2]
            )
    assert reference_summary(report(path, "p", "a")) == {
        "paired_reference_comparisons": 3,
        "reference_comparisons_unavailable": 0,
        "primary_critical": 2,
        "alternate_critical": 2,
        "both_critical": 1,
        "lexical_agreement_despite_primary_critical": 1,
        "risk_skipped_primary_critical": 1,
    }
