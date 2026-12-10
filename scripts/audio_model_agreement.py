"""Compare local ASR candidates without inventing a merged transcript."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from app.audio_agreement import agreement_tokens as agreement_tokens
from app.audio_agreement import compare, needs_contrast


def reference_status(row: dict | None) -> str:
    """Compare with the supplied reference, without assuming semantic equality."""
    if row is None or row.get("status") != "ok" or not row.get("reference"):
        return "unavailable"
    result = compare({"hypothesis": row["reference"], "status": "ok"}, row)
    if result.get("critical_hint"):
        return "critical_disagreement"
    return result["status"]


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
        if (
            primary is not None
            and alternate is not None
            and primary.get("reference") != alternate.get("reference")
        ):
            raise ValueError("Inconsistent references for the same recording")
        output.append(
            {
                "id": recording,
                "profile": profile,
                "condition": condition,
                "primary_model": primary_model,
                "alternate_model": alternate_model,
                **result,
                "primary_reference_status": reference_status(primary),
                "alternate_reference_status": reference_status(alternate),
                "risk_selected": (
                    needs_contrast(primary["hypothesis"])
                    if primary is not None and primary["status"] == "ok"
                    else None
                ),
                "alternate_elapsed_seconds": (
                    float(alternate["elapsed_seconds"])
                    if alternate is not None
                    else None
                ),
                "sum_elapsed_seconds": round(
                    sum(float(row["elapsed_seconds"]) for row in rows.values()), 3
                ),
            }
        )
    return output


def policy_summary(results: list[dict]) -> dict:
    """Replay the actual risk gate; unavailable comparisons are not agreements."""
    eligible = [row for row in results if row["risk_selected"] is not None]
    skipped = [row for row in eligible if not row["risk_selected"]]
    critical = [row for row in eligible if row.get("critical_hint")]
    disagreements = [row for row in eligible if row["status"] == "disagreement"]
    return {
        "eligible_primaries": len(eligible),
        "risk_selected": len(eligible) - len(skipped),
        "risk_skipped": len(skipped),
        "critical_disagreements": len(critical),
        "critical_disagreements_missed": sum(
            not row["risk_selected"] for row in critical
        ),
        "all_disagreements_missed": sum(
            not row["risk_selected"] for row in disagreements
        ),
        "skipped_unavailable_comparisons": sum(
            row["status"] == "unavailable" for row in skipped
        ),
        "estimated_alternate_seconds_saved": round(
            sum(row["alternate_elapsed_seconds"] or 0 for row in skipped), 3
        ),
    }


def reference_summary(results: list[dict]) -> dict:
    """Aggregate reference-relative lexical errors, including common errors."""
    known = [
        row
        for row in results
        if row["primary_reference_status"] != "unavailable"
        and row["alternate_reference_status"] != "unavailable"
    ]
    primary_critical = [
        row
        for row in known
        if row["primary_reference_status"] == "critical_disagreement"
    ]
    alternate_critical = [
        row
        for row in known
        if row["alternate_reference_status"] == "critical_disagreement"
    ]
    return {
        "paired_reference_comparisons": len(known),
        "reference_comparisons_unavailable": len(results) - len(known),
        "primary_critical": len(primary_critical),
        "alternate_critical": len(alternate_critical),
        "both_critical": sum(
            row["alternate_reference_status"] == "critical_disagreement"
            for row in primary_critical
        ),
        "lexical_agreement_despite_primary_critical": sum(
            row["status"] == "lexical_agreement" for row in primary_critical
        ),
        "risk_skipped_primary_critical": sum(
            row["risk_selected"] is False for row in primary_critical
        ),
    }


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
                "risk_policy_replay": policy_summary(results),
                "reference_relative_lexical": reference_summary(results),
            }
        )
    )


if __name__ == "__main__":
    main()
