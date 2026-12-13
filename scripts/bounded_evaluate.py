"""Candidate order evaluation with an outer 1800-second process deadline.

Run only on an approved de-identified dataset. No inference without explicit consent.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.excel import read_catalog, read_mapping
from app.llm import prompt_version
from app.security import private_file
from app.settings import Settings
from scripts.evaluate import evaluate_case, prepare_cases, sha256
from scripts.evaluation_report import summarize
from scripts.evaluation_supervisor import remaining_call_seconds, supervise


def native_profile(profile: object, *, port: int, model: str) -> list[str]:
    """Accept only the existing native local benchmark's launch flags."""
    if (
        not isinstance(profile, list)
        or not profile
        or any(not isinstance(value, str) or not value for value in profile)
        or not Path(profile[0]).is_absolute()
        or not Path(profile[0]).is_file()
        or Path(profile[0]).name.lower() not in {"llama-server", "llama-server.exe"}
    ):
        raise ValueError("Expected a trusted native llama-server argv JSON list.")
    valued = {
        "--model",
        "--alias",
        "--host",
        "--port",
        "--ctx-size",
        "--n-gpu-layers",
        "--threads",
        "--temp",
        "--reasoning-budget",
        "-np",
    }
    switches = {"--jinja", "--no-mmproj", "--no-webui"}
    options: dict[str, str] = {}
    index = 1
    while index < len(profile):
        flag = profile[index]
        if flag in options or flag not in valued | switches:
            raise ValueError("Unexpected or duplicate local server option.")
        if flag in switches:
            options[flag] = ""
            index += 1
        else:
            if index + 1 >= len(profile) or profile[index + 1].startswith("--"):
                raise ValueError("Missing local server option value.")
            options[flag] = profile[index + 1]
            index += 2
    if (
        options.get("--host") != "127.0.0.1"
        or options.get("--port") != str(port)
        or options.get("--alias") != model
        or not Path(options.get("--model", "")).is_absolute()
        or not Path(options.get("--model", "")).is_file()
        or "--no-webui" not in options
    ):
        raise ValueError("Local server profile must match loopback, model and port.")
    return profile


def child(args: argparse.Namespace) -> None:
    deadline = float(os.environ["MEP_EVALUATION_DEADLINE"])
    report = Path(os.environ["MEP_EVALUATION_REPORT"])
    settings = Settings.from_env()
    if (
        settings.ai_provider not in {"openai", "llama_cpp"}
        or settings.fallback
        or settings.auto_accept
        or settings.model != args.model
        or (settings.ai_provider == "openai" and not args.allow_paid_api)
    ):
        raise ValueError("Unexpected evaluation configuration.")
    settings.validate_provider()
    if sha256(args.cases) != args.dataset_sha256:
        raise ValueError("Dataset hash mismatch.")
    catalog_path = settings.data / "catalog.xlsx"
    catalog = read_catalog(catalog_path, read_mapping(settings.config))
    cases = prepare_cases(args.cases, settings, catalog)
    if len(cases) != args.expected_cases:
        raise ValueError("Unexpected evaluation case count.")
    metadata = {
        "source_sha": args.source_sha,
        "dataset_sha256": args.dataset_sha256,
        "catalog_sha256": sha256(catalog_path),
        "mapping_sha256": sha256(settings.config),
        "model": settings.model,
        "provider": settings.ai_provider,
        "model_profile_sha256": args.profile_sha256,
        "prompt_version": prompt_version(settings),
        "max_output_tokens": settings.max_output_tokens,
        "planned_cases": len(cases),
    }
    for name in ("metadata.json", "cases.jsonl", "summary.json"):
        private_file(report / name)
    (report / "metadata.json").write_text(json.dumps(metadata) + "\n", encoding="utf-8")
    rows = []
    with (report / "cases.jsonl").open("w", encoding="utf-8") as stream:
        for case in cases:
            try:
                timeout = remaining_call_seconds(deadline, settings.ai_timeout_seconds)
            except TimeoutError:
                break
            with httpx.Client(
                timeout=timeout,
                trust_env=False,
                follow_redirects=False,
                transport=httpx.HTTPTransport(retries=0),
            ) as client:
                row = evaluate_case(case, client, settings, settings.model, catalog)
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush()
            rows.append(row)
    summary = {
        **metadata,
        **(summarize(rows) if rows else {"cases": 0}),
        "evaluation_status": "complete"
        if len(rows) == len(cases) and time.monotonic() < deadline
        else "incomplete",
    }
    (report / "summary.json").write_text(json.dumps(summary) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--dataset-sha256", required=True)
    parser.add_argument("--profile-sha256", required=True)
    parser.add_argument("--expected-cases", required=True, type=int)
    parser.add_argument("--model", required=True)
    parser.add_argument("--native-server-profile", type=Path)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--allow-paid-api", action="store_true")
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not args.run:
        parser.error("Explicit --run required.")
    for value, length in (
        (args.source_sha, 40),
        (args.dataset_sha256, 64),
        (args.profile_sha256, 64),
    ):
        if len(value) != length or any(c not in "0123456789abcdef" for c in value):
            parser.error("Expected lowercase hexadecimal fingerprints.")
    if not 1 <= args.expected_cases <= 1000:
        parser.error("Invalid evaluation case count.")
    if args.child:
        child(args)
        return
    started = time.monotonic()
    root = Path(__file__).resolve().parents[1]
    if Path.cwd().resolve() != root:
        parser.error("Run from the clean repository root.")
    head = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True, timeout=5
    ).strip()
    dirty = subprocess.check_output(
        ["git", "status", "--porcelain"], text=True, timeout=5
    ).strip()
    if head != args.source_sha or dirty:
        parser.error("Expected the pinned clean source revision.")
    if os.name == "posix":
        os.umask(0o077)
    command = [
        sys.executable,
        "-m",
        "scripts.bounded_evaluate",
        *(sys.argv[1:] if argv is None else argv),
        "--child",
    ]
    server_command = None
    server_port = None
    if args.native_server_profile is not None:
        settings = Settings.from_env()
        settings.validate_provider(require_key=False)
        url = urlsplit(settings.ai_base_url)
        if settings.ai_provider != "llama_cpp" or url.hostname != "127.0.0.1":
            parser.error("Native owned server requires IPv4 loopback llama_cpp.")
        if sha256(args.native_server_profile) != args.profile_sha256:
            parser.error("Native server profile hash mismatch.")
        profile = json.loads(args.native_server_profile.read_text(encoding="utf-8"))
        server_port = url.port
        assert server_port is not None
        server_command = native_profile(profile, port=server_port, model=args.model)
    status = supervise(
        command,
        args.report,
        seconds=1800 - (time.monotonic() - started),
        server_command=server_command,
        server_port=server_port,
    )
    print(status)
    if status != "complete":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
