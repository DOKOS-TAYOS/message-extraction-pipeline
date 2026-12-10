"""Compare local ASR candidates without inventing a merged transcript."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from app.audio_agreement import agreement_tokens as agreement_tokens
from app.audio_agreement import compare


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
