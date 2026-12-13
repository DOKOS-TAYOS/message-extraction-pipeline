"""Outer deadline for an evaluator and optional owned native local server."""

import json
import math
import os
import socket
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
    server_command: list[str] | None = None,
    server_port: int | None = None,
) -> str:
    """Own direct native children only; neither may spawn descendants."""
    started = time.monotonic()
    if (
        not math.isfinite(seconds)
        or not math.isfinite(reserve)
        or not 0 < reserve < seconds <= MAX_SECONDS
        or not command
        or (server_command is None) != (server_port is None)
        or (server_command is not None and not server_command)
        or (server_port is not None and not 1 <= server_port <= 65535)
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
    server = None

    def port_open() -> bool:
        assert server_port is not None
        try:
            with socket.create_connection(("127.0.0.1", server_port), timeout=0.1):
                return True
        except OSError:
            return False

    try:
        # Keep the final fraction of the reserve for kill/reap and status.
        kill_at = deadline - min(2.0, reserve / 2)
        if server_command is not None:
            if port_open():
                reason = "port_in_use"
                return status
            server_env = {
                k: v
                for k, v in env.items()
                if not k.startswith(("LLAMA_ARG_", "MWA_"))
                and k not in {"OPENAI_API_KEY", "LLAMA_API_KEY", "AI_API_KEY"}
            }
            server = subprocess.Popen(
                server_command,
                env=server_env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            while time.monotonic() < deadline - reserve:
                if server.poll() is not None:
                    reason = "server_exited"
                    return status
                if port_open():
                    break
                time.sleep(0.05)
            else:
                reason = "server_startup_deadline"
                return status
        process = subprocess.Popen(
            command,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        while process.poll() is None and time.monotonic() < kill_at:
            if server is not None and server.poll() is not None:
                reason = "server_exited"
                break
            try:
                process.wait(timeout=min(0.1, max(0.0, kill_at - time.monotonic())))
            except subprocess.TimeoutExpired:
                continue
        if process.poll() is None and reason != "server_exited":
            reason = "deadline"
        elif reason != "server_exited":
            if (
                process.returncode == 0
                and time.monotonic() < kill_at
                and (server is None or server.poll() is None)
            ):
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
        owned = [child for child in (process, server) if child is not None]
        for child in owned:
            if child.poll() is None:
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
        for child in owned:
            try:
                child.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                status, reason = "incomplete", "cleanup_unverified"
        if time.monotonic() >= deadline and reason != "cleanup_unverified":
            status = "incomplete"
            reason = "deadline"
        write_status(status_file, {"status": status, "reason": reason})
    return status


def remaining_call_seconds(deadline: float, configured: int) -> float:
    remaining = deadline - time.monotonic()
    if not math.isfinite(remaining) or remaining <= 0 or configured <= 0:
        raise TimeoutError("Evaluation call budget exhausted.")
    return min(float(configured), remaining)
