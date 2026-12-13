"""Outer deadline for a single owned evaluator process, not a model server."""

import json
import math
import os
import subprocess
import time
from pathlib import Path

from app.security import private_file

MAX_SECONDS = 1800


def write_status(path: Path, data: dict) -> None:
    temporary = path.with_suffix(".tmp")
    private_file(temporary)
    temporary.write_text(json.dumps(data, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def supervise(
    command: list[str],
    report: Path,
    *,
    seconds: float = MAX_SECONDS,
    reserve: float = 10.0,
) -> str:
    """Own and kill one direct child; the child must never spawn other processes."""
    started = time.monotonic()
    if (
        not math.isfinite(seconds)
        or not math.isfinite(reserve)
        or not 0 < reserve < seconds <= MAX_SECONDS
        or not command
    ):
        raise ValueError("Invalid evaluation deadline.")
    deadline = started + seconds
    report.mkdir(mode=0o700, parents=False, exist_ok=False)
    status_file = report / "supervisor.json"
    write_status(status_file, {"status": "incomplete", "reason": "running"})
    env = dict(os.environ)
    env["MEP_EVALUATION_DEADLINE"] = str(deadline - reserve)
    env["MEP_EVALUATION_REPORT"] = str(report.resolve())
    status = "incomplete"
    reason = "child_failed"
    process = None
    try:
        # Keep the final fraction of the reserve for kill/reap and status.
        kill_at = deadline - min(2.0, reserve / 2)
        process = subprocess.Popen(
            command,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            code = process.wait(timeout=max(0.0, kill_at - time.monotonic()))
        except subprocess.TimeoutExpired:
            reason = "deadline"
        else:
            if code == 0 and time.monotonic() < kill_at:
                try:
                    with (report / "summary.json").open(encoding="utf-8") as stream:
                        summary = json.load(stream)
                    if summary.get("evaluation_status") == "complete":
                        status, reason = "complete", "finished"
                    else:
                        reason = "partial"
                except (OSError, ValueError, AttributeError):
                    reason = "missing_summary"
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            try:
                process.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                reason = "cleanup_unverified"
        if time.monotonic() >= deadline:
            status = "incomplete"
            reason = "deadline"
        write_status(status_file, {"status": status, "reason": reason})
    return status


def remaining_call_seconds(deadline: float, configured: int) -> float:
    remaining = deadline - time.monotonic()
    if not math.isfinite(remaining) or remaining <= 0 or configured <= 0:
        raise TimeoutError("Evaluation call budget exhausted.")
    return min(float(configured), remaining)
