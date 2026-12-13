"""Replay the captured clarification extractions through the review-only candidate."""

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from app.domain import Extraction, Order, check_order, propose
from app.excel import read_catalog, read_mapping
from app.observability import issue_codes
from benchmarks.orders.case_diagnostics import (
    DIRECT,
    REPO,
    ROOT,
    export_stage,
    load_json,
    rows,
    snapshot_key,
    stage_counts,
)
from benchmarks.orders.run_local import CATALOG_HASH, verify_fixtures

CLARIFICATION_RESULT = "3109bd9a8b98a2ed28406cbe6c9ea1f3f8df35c4"
STAGES = (*DIRECT, "worker", "unit-alias-focus-9")


def find_run(summary: dict[str, Any]) -> Path:
    matches = [
        path.parent
        for path in (REPO / "data" / "order-benchmark").glob("*/public-summary.json")
        if load_json(path) == summary
    ]
    if len(matches) != 1:
        raise ValueError(
            "Expected one private run matching the published clarification."
        )
    return matches[0]


def contexts(stage: str) -> list[tuple[str, dict | None]]:
    if stage != "worker":
        return [
            ("\n".join(m["text"] for m in case["messages"]), case["current"])
            for case in rows(ROOT / "fixtures" / f"{stage}.v2.jsonl")
        ]
    result = []
    for sequence in rows(ROOT / "fixtures" / "paired-local-worker-3.jsonl"):
        current = None
        for turn in sequence["turns"]:
            result.append(("\n".join(turn["messages"]), current))
            current = turn["order"]
    return result


def main() -> None:
    verify_fixtures()
    published = load_json(ROOT / "results" / "local-clarification-v1.json")
    public = load_json(ROOT / "results" / "local-clarification-cases-v1.json")
    run = find_run(published)
    catalog_path = run / "data" / "catalog.xlsx"
    book = load_workbook(catalog_path, read_only=True)
    try:
        cells = list(book["Catalogo"].values)
    finally:
        book.close()
    digest = hashlib.sha256(
        json.dumps(cells, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if digest != CATALOG_HASH:
        raise ValueError("Original synthetic catalog does not match the baseline.")
    catalog = read_catalog(catalog_path, read_mapping(REPO / "config" / "mapping.json"))
    output: dict[str, Any] = {
        "experiment": "quantity-direction-replay",
        "original_result_revision": CLARIFICATION_RESULT,
        "replay_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
        ).strip(),
        "prompt_version": published["prompt_version"],
        "inference_calls": 0,
        "holdout_used": False,
        "stages": {},
    }
    for stage in STAGES:
        original = export_stage(run, published, stage)
        if original != public["stages"][stage]:
            raise ValueError("Original private rows do not match the published report.")
        private = rows(run / "marketing-profile" / stage / "cases.jsonl")
        replayed = []
        unmatched = []
        additional = []
        for raw, safe, (source, previous) in zip(
            private, original, contexts(stage), strict=True
        ):
            try:
                extraction = Extraction.model_validate(raw["extraction"])
                current = (
                    check_order(Order.model_validate(previous), catalog)
                    if previous is not None
                    else None
                )
                proposal, issues = propose(extraction, current, source, catalog)
                codes = set(issue_codes(issues, len(extraction.ambiguities)))
                review = bool(issues) or (
                    proposal is None and extraction.intent != "non_order"
                )
                if review and not codes:
                    codes.add("missing_proposal")
                old_codes = set(safe["issue_codes"])
                if (
                    safe["error"]
                    or extraction.intent != safe["actual_intent"]
                    or snapshot_key(
                        proposal.model_dump() if proposal is not None else None
                    )
                    != snapshot_key(raw["proposed_order"])
                    or not old_codes <= codes
                    or codes - old_codes - {"operation_semantics"}
                    or (safe["review"] and not review)
                ):
                    raise ValueError("Replay differs beyond the review-only candidate")
            except (ValueError, KeyError, TypeError):
                # Masked worker evidence may not be replayable; do not infer missing data.
                unmatched.append(safe["case_id"])
                continue
            replayed.append({**safe, "review": review, "issue_codes": sorted(codes)})
            if review and not safe["review"]:
                additional.append(safe["case_id"])
        output["stages"][stage] = {
            "cases": len(original),
            "replayed": len(replayed),
            "not_reproduced": unmatched,
            "additional_review_case_ids": additional,
            "before": stage_counts(original),
            "after": stage_counts(replayed) if not unmatched else None,
        }
    destination = run / "public-direction-replay.json"
    with destination.open("x", encoding="utf-8") as stream:
        json.dump(output, stream, indent=2)
        stream.write("\n")
    print(destination)


if __name__ == "__main__":
    main()
