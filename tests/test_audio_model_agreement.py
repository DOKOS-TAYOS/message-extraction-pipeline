"""Synthetic tests for the evaluation-only agreement report."""

import csv
from pathlib import Path

import pytest

from app.audio_agreement import needs_contrast
from scripts.audio_model_agreement import agreement_tokens, compare, report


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
