"""Compare local ASR candidates without inventing a merged transcript."""

import argparse
import csv
import json
import re
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

CARDINALS = {
    word: value
    for value, word in enumerate(
        "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce "
        "trece catorce quince dieciséis diecisiete dieciocho diecinueve veinte "
        "veintiuno veintidós veintitrés veinticuatro veinticinco veintiséis "
        "veintisiete veintiocho veintinueve".split()
    )
}
TENS = {
    word: value
    for value, word in enumerate(
        "treinta cuarenta cincuenta sesenta setenta ochenta noventa".split(), 3
    )
}
UNITS = set(
    "hora horas minuto minutos segundo segundos kilo kilos kilogramo kilogramos "
    "gramo gramos litro litros mililitro mililitros caja cajas botella botellas "
    "unidad unidades pieza piezas paquete paquetes euro euros".split()
)
CRITICAL = UNITS | set(
    "no ni nunca sin tampoco perdón rectifico rectificación digo excepto salvo "
    "menos más coma medio media mitad cuarto - + %".split()
)
MAX_TOKENS = 2000


def cardinal(words: list[str], start: int) -> tuple[str, int] | None:
    """Recognize a bounded Spanish cardinal, without guessing missing words."""
    if start >= len(words):
        return None
    word = words[start]
    if re.fullmatch(r"[0-9]{1,9}", word):
        return word, start + 1
    if word in CARDINALS:
        return str(CARDINALS[word]), start + 1
    if word in {"un", "una"} and start + 1 < len(words):
        if words[start + 1] in UNITS:
            return "1", start + 1
    if word in TENS:
        value = 10 * TENS[word]
        if start + 2 < len(words) and words[start + 1] == "y":
            last = CARDINALS.get(words[start + 2], 0)
            if 1 <= last <= 9:
                return str(value + last), start + 3
        return str(value), start + 1
    return None


def agreement_tokens(text: str) -> list[str]:
    """Diagnostic lexical equivalence only; original text remains untouched."""
    words = re.findall(r"[0-9]+(?:[,.][0-9]+)*|[^\W\d_]+|[-+%]", text.casefold())
    if not words or len(words) > MAX_TOKENS:
        raise ValueError("Invalid or oversized transcript for agreement analysis")
    output = []
    i = 0
    while i < len(words):
        number = cardinal(words, i)
        if number is not None:
            value, end = number
            if end < len(words) and words[end] == "coma":
                fraction = cardinal(words, end + 1)
                if fraction is not None and len(fraction[0]) <= 2:
                    # No inferred separator, regrouping of digits, or rounding.
                    value += "," + fraction[0]
                    end = fraction[1]
            output.append("#" + value)
            i = end
        else:
            word = words[i]
            output.append("#" + word if word[0].isdigit() else word)
            i += 1
    return output


def differences(primary: list[str], alternate: list[str]) -> list[dict]:
    spans = []
    matcher = SequenceMatcher(None, primary, alternate, autojunk=False)
    for tag, i, j, k, end in matcher.get_opcodes():
        if tag == "equal":
            continue
        left, right = primary[i:j], alternate[k:end]
        spans.append(
            {
                "primary_span": left,
                "alternate_span": right,
                "primary_token_range": [i, j],
                "critical_hint": any(
                    word.startswith("#") or word in CRITICAL for word in left + right
                ),
            }
        )
    return spans


def compare(primary: dict | None, alternate: dict | None) -> dict:
    """A disagreement or missing candidate never silently approves or rewrites."""
    if (
        primary is None
        or alternate is None
        or any(row["status"] != "ok" for row in (primary, alternate))
    ):
        return {"status": "unavailable", "differences": [], "requires_review": True}
    try:
        left = agreement_tokens(primary["hypothesis"])
        right = agreement_tokens(alternate["hypothesis"])
    except ValueError:
        return {"status": "unavailable", "differences": [], "requires_review": True}
    spans = differences(left, right)
    return {
        "status": "disagreement" if spans else "lexical_agreement",
        "critical_hint": any(span["critical_hint"] for span in spans),
        "differences": spans,
        "requires_review": True,
    }


def report(detail: Path, primary_model: str, alternate_model: str) -> list[dict]:
    if primary_model == alternate_model:
        raise ValueError("Choose two distinct model IDs")
    groups = defaultdict(dict)
    with detail.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            if row["model"] not in {primary_model, alternate_model}:
                continue
            key = row["id"], row["profile"], row["condition"]
            if row["model"] in groups[key]:
                raise ValueError("Duplicate model result for the same recording")
            groups[key][row["model"]] = row
    if not groups:
        raise ValueError("No requested model results")
    output = []
    for (recording, profile, condition), rows in sorted(groups.items()):
        primary, alternate = rows.get(primary_model), rows.get(alternate_model)
        result = compare(primary, alternate)
        output.append(
            {
                "id": recording,
                "profile": profile,
                "condition": condition,
                "primary_model": primary_model,
                "alternate_model": alternate_model,
                **result,
                "sum_elapsed_seconds": round(
                    sum(float(row["elapsed_seconds"]) for row in rows.values()), 3
                ),
            }
        )
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--detail", required=True, type=Path)
    parser.add_argument("--primary", default="parakeet-v3")
    parser.add_argument("--alternate", default="whisper-base")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    results = report(args.detail, args.primary, args.alternate)
    # The report can contain private transcript excerpts. Never overwrite or
    # print them implicitly; keep the file with the private evaluation data.
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(results, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(
        json.dumps(
            {
                "notes": len(results),
                "lexical_agreement": sum(
                    row["status"] == "lexical_agreement" for row in results
                ),
                "disagreement": sum(row["status"] == "disagreement" for row in results),
                "unavailable": sum(row["status"] == "unavailable" for row in results),
                "critical_hint": sum(bool(row.get("critical_hint")) for row in results),
            }
        )
    )


if __name__ == "__main__":
    main()
