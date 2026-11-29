"""Scan retained GitHub Actions logs without printing their contents.

Run this script from the repository in bounded batches. Its JSON state file
stores run/attempt IDs, scan status, and pattern counts only, so runs can resume
without persisting log text or matched values.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REPOSITORY = "DOKOS-TAYOS/message-extraction-pipeline"
EMAIL_PATTERN = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
TUNNEL_PATTERN = re.compile(
    r"https?://[a-z0-9-]+\.(?:ngrok-free\.app|ngrok\.io|trycloudflare\.com|"
    r"loca\.lt|localtunnel\.me|localhost\.run|serveo\.net)\b",
    re.IGNORECASE,
)
DATA_FILE_PATTERN = re.compile(
    r"\b[^\s/\\]+\.(?:xlsx?|xlsm|csv|sqlite|db|bak|dump|sql|pem|p12|pfx|kdbx)\b",
    re.IGNORECASE,
)
PHONE_CONTEXT_PATTERN = re.compile(
    r"\b(?:wa_id|phone(?:_number)?|telephone|mobile)\b[^\d\r\n]{0,12}"
    r"\+?\d[\d .()-]{7,}\d",
    re.IGNORECASE,
)
SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bwhsec_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{20,}", re.IGNORECASE),
    re.compile(
        r"\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)"
        r"\s*[:=]\s*[\"']?[A-Za-z0-9/_+=.-]{12,}",
        re.IGNORECASE,
    ),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
)
SYNTHETIC_DOMAINS = {
    "example.com",
    "example.org",
    "example.net",
    "test.invalid",
    "users.noreply.github.com",
}
SYNTHETIC_CONTEXT = re.compile(
    r"(?i)(?:synthetic|fixture|mock|dummy|fake|placeholder|redacted|\*{3,})"
)
SYNTHETIC_FILE_NAME = re.compile(
    r"(?i)(?:test|fixture|sample|demo|synthetic|catalog|template|order)[-_ .]"
)


def run_gh(
    arguments: list[str], timeout_seconds: int = 60
) -> subprocess.CompletedProcess[str]:
    """Run GitHub CLI with captured output, never forwarding it to the console."""
    return subprocess.run(
        ["gh", *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        check=False,
    )


def load_inventory() -> list[dict[str, Any]]:
    """List every known workflow run and each recorded attempt."""
    response = run_gh(
        [
            "api",
            "--paginate",
            f"repos/{REPOSITORY}/actions/runs?per_page=100",
            "--jq",
            ".workflow_runs[] | [.id,.run_attempt,.status,.event,.name,.created_at] | @tsv",
        ]
    )
    if response.returncode != 0:
        raise RuntimeError("Could not read Actions run inventory from GitHub.")

    inventory: list[dict[str, Any]] = []
    for row in response.stdout.splitlines():
        fields = row.split("\t", maxsplit=5)
        if len(fields) != 6:
            continue
        run_id, latest_attempt, status, event, workflow, created_at = fields
        for attempt in range(1, int(latest_attempt) + 1):
            inventory.append(
                {
                    "key": f"{run_id}:{attempt}",
                    "run_id": int(run_id),
                    "attempt": attempt,
                    "status": status,
                    "event": event,
                    "workflow": workflow,
                    "created_at": created_at,
                }
            )
    return inventory


def default_state_path() -> Path:
    """Return a user-local path outside the repository for resumable state."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / ".local" / "share"
    return base / "message-extraction-pipeline" / "actions-log-audit.json"


def read_state(path: Path) -> dict[str, Any]:
    """Load resumable state or initialize a new audit state."""
    if not path.exists():
        return {"repository": REPOSITORY, "items": {}}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            "The audit state file is unreadable; preserve it and inspect it."
        ) from exc
    if state.get("repository") != REPOSITORY or not isinstance(
        state.get("items"), dict
    ):
        raise RuntimeError(
            "The audit state file belongs to another repository or is invalid."
        )
    return state


def write_state(path: Path, state: dict[str, Any]) -> None:
    """Atomically save progress without including log content or matched values."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f"{path.suffix}.tmp")
    temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
    temporary.replace(path)


def update_inventory(state: dict[str, Any], inventory: list[dict[str, Any]]) -> None:
    """Add newly observed runs and requeue logs that were previously in progress."""
    items: dict[str, Any] = state["items"]
    for entry in inventory:
        saved = items.get(entry["key"])
        if saved is None:
            items[entry["key"]] = {**entry, "scan_status": "pending"}
        else:
            saved.update({key: entry[key] for key in entry if key != "key"})
            if (
                saved.get("scan_status") == "deferred"
                and entry["status"] == "completed"
            ):
                saved["scan_status"] = "pending"


def classify_email(line: str) -> tuple[int, int]:
    """Count emails as synthetic/public metadata or unresolved, without storing them."""
    known = 0
    unresolved = 0
    for match in EMAIL_PATTERN.finditer(line):
        domain = match.group(0).rsplit("@", maxsplit=1)[1].lower()
        if (
            domain in SYNTHETIC_DOMAINS
            or domain.endswith(".example")
            or match.group(0).lower() == "noreply@github.com"
        ):
            known += 1
        else:
            unresolved += 1
    return known, unresolved


def scan_log(log_text: str) -> dict[str, int]:
    """Count sensitive-pattern candidates and obvious synthetic placeholders."""
    counts = {
        "synthetic_email_or_noreply": 0,
        "unresolved_email": 0,
        "synthetic_or_masked_secret": 0,
        "unresolved_secret": 0,
        "tunnel_url": 0,
        "synthetic_data_file_reference": 0,
        "unresolved_data_file_reference": 0,
        "synthetic_phone_reference": 0,
        "unresolved_phone_reference": 0,
    }
    for line in log_text.splitlines():
        synthetic_emails, unresolved_emails = classify_email(line)
        counts["synthetic_email_or_noreply"] += synthetic_emails
        counts["unresolved_email"] += unresolved_emails

        secret_matches = sum(len(pattern.findall(line)) for pattern in SECRET_PATTERNS)
        if secret_matches:
            if SYNTHETIC_CONTEXT.search(line) or "<redacted>" in line.lower():
                counts["synthetic_or_masked_secret"] += secret_matches
            else:
                counts["unresolved_secret"] += secret_matches

        counts["tunnel_url"] += len(TUNNEL_PATTERN.findall(line))

        file_matches = list(DATA_FILE_PATTERN.finditer(line))
        if file_matches:
            synthetic_names = all(
                SYNTHETIC_FILE_NAME.search(match.group(0)) for match in file_matches
            )
            if (
                SYNTHETIC_CONTEXT.search(line)
                or re.search(r"(?i)(?:test|tmp|temp)[-_ .]", line)
                or synthetic_names
            ):
                counts["synthetic_data_file_reference"] += len(file_matches)
            else:
                counts["unresolved_data_file_reference"] += len(file_matches)

        phone_matches = len(PHONE_CONTEXT_PATTERN.findall(line))
        if phone_matches:
            if SYNTHETIC_CONTEXT.search(line) or re.search(r"(?i)\btest\b", line):
                counts["synthetic_phone_reference"] += phone_matches
            else:
                counts["unresolved_phone_reference"] += phone_matches
    return counts


def unavailable_log(stderr: str) -> bool:
    """Identify explicit missing or expired log responses without printing them."""
    return bool(
        re.search(
            r"(?i)(HTTP 404|not found|no logs? available|log archive.*(?:expired|unavailable))",
            stderr,
        )
    )


def fetch_attempt(
    item: dict[str, Any], timeout_seconds: int
) -> tuple[str, dict[str, int] | None]:
    """Fetch and scan one run attempt; return only status and counts."""
    if item["status"] != "completed":
        return "deferred", None
    try:
        response = run_gh(
            [
                "run",
                "view",
                str(item["run_id"]),
                "--repo",
                REPOSITORY,
                "--attempt",
                str(item["attempt"]),
                "--log",
            ],
            timeout_seconds=timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        return "deferred", None
    if response.returncode != 0:
        return (
            ("unavailable", None)
            if unavailable_log(response.stderr)
            else ("deferred", None)
        )
    return "reviewed", scan_log(response.stdout)


def summarize(state: dict[str, Any]) -> dict[str, Any]:
    """Return coverage and finding totals without sensitive values."""
    items = list(state["items"].values())
    categories = sorted(
        {category for item in items for category in item.get("counts", {})}
    )
    totals = {category: 0 for category in categories}
    for item in items:
        for category, count in item.get("counts", {}).items():
            totals[category] += count
    return {
        "total_attempts": len(items),
        "reviewed": sum(item.get("scan_status") == "reviewed" for item in items),
        "unavailable": sum(item.get("scan_status") == "unavailable" for item in items),
        "pending": sum(item.get("scan_status") == "pending" for item in items),
        "deferred": sum(item.get("scan_status") == "deferred" for item in items),
        "pending_or_deferred": sum(
            item.get("scan_status") in {"pending", "deferred"} for item in items
        ),
        "pattern_counts": totals,
    }


def main() -> int:
    """Process one bounded batch and persist resumable results."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=5)
    parser.add_argument("--timeout-seconds", type=int, default=45)
    parser.add_argument("--retry-deferred", action="store_true")
    parser.add_argument("--run-id", type=int, action="append")
    parser.add_argument("--state-file", type=Path, default=default_state_path())
    args = parser.parse_args()
    if args.batch_size < 1 or args.timeout_seconds < 1:
        parser.error("batch size and timeout must be positive")

    try:
        inventory = load_inventory()
        state = read_state(args.state_file)
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    update_inventory(state, inventory)
    items = state["items"]
    batch = [
        item
        for item in items.values()
        if (args.run_id is None or item["run_id"] in args.run_id)
        and (
            item.get("scan_status") == "pending"
            or (args.retry_deferred and item.get("scan_status") == "deferred")
        )
    ][: args.batch_size]
    for item in batch:
        status, counts = fetch_attempt(item, args.timeout_seconds)
        item["scan_status"] = status
        if counts is not None:
            item["counts"] = counts
        write_state(args.state_file, state)
        print(
            f"run={item['run_id']} attempt={item['attempt']} status={status} "
            f"candidate_counts={json.dumps(counts or {})}"
        )

    write_state(args.state_file, state)
    print(
        json.dumps({"coverage": summarize(state), "state_file": str(args.state_file)})
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
