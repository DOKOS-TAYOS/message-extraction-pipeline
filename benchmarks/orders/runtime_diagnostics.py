"""Collect bounded, allowlisted evidence from existing full-suite runs; no inference."""

import json
import math
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from benchmarks.orders.case_diagnostics import (
    ROOT,
    labels,
    load_json,
    safe_case,
    stage_counts,
)
from benchmarks.orders.run_local import REPO, port_open, sha, verify_fixtures

REVISION = "2e96dbd06c4adc748dfa54b80f4d535a4f311e5c"
SUITES = ("expanded-main-300", "legacy-360")
SIGNALS = {
    "cuda_error": r"cuda.*(?:error|failed)|(?:error|failed).*cuda",
    "out_of_memory": r"out of memory|cuda_error_out_of_memory",
    "timeout": r"timed out|timeout",
    "cancel": r"cancel(?:led|ing|ation)?",
    "slot_error": r"slot.*(?:error|failed)",
    "prompt_eval": r"prompt eval time\s*=",
    "generation_eval": r"^\s*(?!.*prompt eval time).*eval time\s*=",
    "http_completion": r"POST /v1/chat/completions",
    "server_exit": r"SIGTERM|SIGKILL|shutting down|server stopped",
}


def log_signals(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"available": False}
    matches: dict[str, dict[str, int]] = {}
    count = 0
    with path.open(encoding="utf-8", errors="replace") as stream:
        for count, line in enumerate(stream, 1):
            for name, pattern in SIGNALS.items():
                if re.search(pattern, line, re.IGNORECASE):
                    item = matches.setdefault(name, {"count": 0, "first_line": count})
                    item["count"] += 1
                    item["last_line"] = count
    return {"available": True, "lines": count, "signals": matches}


def read_prefix(path: Path) -> tuple[list[dict[str, Any]], bool]:
    raw = path.read_bytes()
    lines = raw.splitlines()
    result = []
    for index, line in enumerate(lines):
        try:
            result.append(json.loads(line))
        except (ValueError, UnicodeError):
            if index == len(lines) - 1 and not raw.endswith(b"\n"):
                return result, True
            raise
    return result, False


def inspect_run(run: Path, suite: str, summary: dict[str, Any]) -> dict[str, Any]:
    report = run / "marketing-profile" / suite
    meta = load_json(report / "metadata.json")
    fixture = ROOT / "fixtures" / f"{suite}.v2.jsonl"
    gold = labels(suite)
    expected_meta = {
        "provider": "llama_cpp",
        "model": "qwen3.5-4b",
        "prompt_version": summary["prompt_version"],
        "dataset_sha256": sha(fixture),
        "catalog_sha256": sha(run / "data" / "catalog.xlsx"),
        "mapping_sha256": sha(REPO / "config" / "mapping.json"),
        "planned_cases": len(gold),
        "capture_synthetic_extractions": True,
    }
    if any(meta.get(key) != value for key, value in expected_meta.items()):
        raise ValueError("metadata mismatch")
    private, truncated = read_prefix(report / "cases.jsonl")
    if len(private) > len(gold):
        raise ValueError("unexpected rows")
    cases = [
        safe_case(row, label)
        for row, label in zip(private, gold[: len(private)], strict=True)
    ]
    seconds = []
    slow = []
    errors = Counter()
    for raw, case in zip(private, cases, strict=True):
        duration = raw["seconds"]
        if (
            type(duration) not in (int, float)
            or not math.isfinite(duration)
            or duration < 0
        ):
            raise ValueError("invalid latency")
        seconds.append(duration)
        code = (case.get("trace") or {}).get("failure_code")
        if case["error"]:
            errors[code or "processing_error"] += 1
        if case["error"] or duration >= 10:
            slow.append(
                {"case_id": case["case_id"], "seconds": duration, "failure_code": code}
            )
    counts = stage_counts(cases)
    if summary["status"] == "completed paired diagnostic":
        if truncated or len(cases) != len(gold):
            raise ValueError("incomplete completed run")
        if any(summary["stages"][suite][key] != value for key, value in counts.items()):
            raise ValueError("aggregate mismatch")
    ordered = sorted(seconds)
    return {
        "status": "complete"
        if len(cases) == len(gold) and not truncated
        else "partial",
        "planned": len(gold),
        "truncated_final_row": truncated,
        "counts": counts,
        "failure_counts": dict(errors),
        "case_seconds_sum": round(sum(seconds), 3),
        "latency_seconds": {
            name: ordered[math.ceil(len(ordered) * fraction) - 1] if ordered else None
            for name, fraction in (("p50", 0.5), ("p95", 0.95), ("max", 1.0))
        },
        "first_case_id": cases[0]["case_id"] if cases else None,
        "last_case_id": cases[-1]["case_id"] if cases else None,
        "slow_or_failed_cases": slow,
        "server_log": log_signals(run / "marketing-profile" / "server.log"),
        "evaluator_log": log_signals(run / "marketing-profile" / f"{suite}.log"),
        "reported_port_closed": summary.get("port_8080_closed") is True,
    }


def legacy_candidates(original: dict[str, Any]) -> dict[str, Any]:
    """Recover matching synthetic prefixes even when the final summary is absent."""
    candidates = []
    rejected = 0
    for meta_path in sorted(
        (REPO / "data" / "order-benchmark").glob(
            "*/marketing-profile/legacy-360/metadata.json"
        )
    ):
        run = meta_path.parents[2]
        try:
            meta = load_json(meta_path)
            if not isinstance(meta, dict):
                raise ValueError("invalid metadata")
            if (
                meta.get("provider") != "llama_cpp"
                or meta.get("model") != "qwen3.5-4b"
                or meta.get("prompt_version") != original["prompt_version"]
                or meta.get("dataset_sha256")
                != sha(ROOT / "fixtures" / "legacy-360.v2.jsonl")
            ):
                continue
            summary_path = run / "public-summary.json"
            summary = {
                "prompt_version": original["prompt_version"],
                "status": "unavailable",
            }
            summary_state = "missing"
            if summary_path.is_file():
                summary_state = "invalid"
                try:
                    loaded = load_json(summary_path)
                    if (
                        isinstance(loaded, dict)
                        and loaded.get("prompt_version") == original["prompt_version"]
                    ):
                        summary = loaded
                        summary_state = "present"
                except (OSError, ValueError):
                    pass
            result = inspect_run(run, "legacy-360", summary)
            revision = summary.get("source_revision")
            verified = False
            if (
                summary_state == "present"
                and summary.get("suite") == "legacy-360"
                and summary.get("experiment") == "full-direct-candidate"
                and summary.get("cloud_calls") == 0
                and summary.get("holdout_used") is False
                and isinstance(revision, str)
                and re.fullmatch(r"[a-f0-9]{40}", revision)
            ):
                verified = (
                    subprocess.run(
                        [
                            "git",
                            "diff",
                            "--quiet",
                            REVISION,
                            revision,
                            "--",
                            "app",
                            "scripts",
                            "config",
                            "requirements.txt",
                            "requirements-dev.txt",
                            "constraints.txt",
                            "pyproject.toml",
                            "benchmarks/orders/fixtures",
                            "benchmarks/orders/dataset-hashes.json",
                            "benchmarks/orders/action-clarification-v1.txt",
                            "benchmarks/orders/run_local.py",
                        ],
                        cwd=REPO,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=10,
                        check=False,
                    ).returncode
                    == 0
                )
            result["summary_state"] = summary_state
            result["source_verified"] = verified
            result["matches_reported_prefix"] = result["counts"]["cases"] == 18
            candidates.append(result)
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
            rejected += 1
    return {
        "status": "candidates" if candidates else "missing_or_invalid_run",
        "matches": len(candidates),
        "rejected_artifacts": rejected,
        "candidates": candidates,
    }


def main() -> None:
    verify_fixtures()
    original = load_json(ROOT / "results" / "local-full-expanded-v1.json")
    matches: dict[str, list[tuple[Path, dict[str, Any]]]] = {SUITES[0]: []}
    for path in (REPO / "data" / "order-benchmark").glob("*/public-summary.json"):
        try:
            summary = load_json(path)
        except (OSError, ValueError):
            continue
        if summary == original:
            matches[SUITES[0]].append((path.parent, summary))
    result: dict[str, Any] = {
        "experiment": "offline-runtime-diagnostic-v2",
        "source_revision": REVISION,
        "inference_calls": 0,
        "cloud_calls": 0,
        "holdout_used": False,
        "port_8080_open_at_inspection": port_open(),
        "runs": {},
    }
    for suite, candidates in matches.items():
        if len(candidates) != 1:
            result["runs"][suite] = {
                "status": "missing_or_ambiguous_run",
                "matches": len(candidates),
            }
            continue
        try:
            run, summary = candidates[0]
            result["runs"][suite] = inspect_run(run, suite, summary)
        except (OSError, ValueError, KeyError, TypeError):
            result["runs"][suite] = {"status": "invalid_or_missing_run_artifacts"}
    result["runs"]["legacy-360"] = legacy_candidates(original)
    destination = ROOT / "results" / "local-runtime-diagnostic-v2.json"
    with destination.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(destination.name)


if __name__ == "__main__":
    main()
