"""Frozen text-only, loopback-only diagnostic for the original Windows/WSL setup."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
BASELINE = "3cb999071ff8dbebeb43d3e6a80719884e6eaf7a"
ALIAS_REVISION = "14d7993513f5d7e940e89b96481c8f5be632c58e"
REVIEW_GUARD_BLOBS = {
    "app/domain.py": "18adb259b397e491e8b78be0a01997d61a73b5a8",
    "app/order_review.py": "fe2287877dfc67b0859dffdfde2ce54b89ca1a00",
    "scripts/evaluation_report.py": "cccd4d82297c4354c6513918f40152065a30e7c7",
}
REVIEW_REVISION = "22fdc1fa0c3b90241dc2be3aaddb711430dfafa6"
OBSERVABILITY_BLOBS = {
    "app/observability.py": "97e17986b87b5336bf59c50c8d2221802e9e2a42",
    "app/providers.py": "29257aa5f7aff8a9d02adaa7dbd5439cbac101ca",
    "app/worker.py": "6a61ea77f27ab0c4b467bb710cb53584f6550cd6",
    "scripts/evaluation_report.py": "6eb0d655ea8daeff42c5fafed26c22efc302db6a",
    "scripts/evaluate.py": "e66b99745f8fc2fd4827987be8348343e9442d5e",
}
DIRECTION_REVISION = "0cd11ca52ef8a9a0e3704bd844e1b57330111f5a"
FULL_SUITES = ("legacy-360", "expanded-main-300")
CLARIFICATION = ROOT / "action-clarification-v1.txt"
PAIRED_SUITE = "paired-local-direct-39"
DATE_REVISION = "d2811bea297d7d1f0526d886d760d3513afcdc04"
AMBIGUITY = ROOT / "action-ambiguity-v1.txt"
AMBIGUITY_BLOB = "4e8387b5545be7d4e59f86e2f3e68036e74ee7b7"
MODEL = "qwen3.5-4b"
MODEL_HASH = "217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14"
BUILD = "c3e91d61"
CATALOG_HASH = "1176f8685ec0d08015359ab2b5122b3f316aeb36c6416ec8e62847544b2ef832"
URL = "http://127.0.0.1:8080"

SUPERVISOR = """import os, signal, subprocess, sys, threading
env = {k: v for k, v in os.environ.items()
       if not k.startswith(('LLAMA_ARG_', 'MWA_'))
       and k not in ('LLAMA_API_KEY', 'OPENAI_API_KEY')}
child = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL,
                         start_new_session=True, env=env)
def stop(*args):
    if child.poll() is not None:
        return
    try:
        os.killpg(child.pid, signal.SIGTERM)
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    except ProcessLookupError:
        pass
def watch():
    sys.stdin.read(1)
    stop()
threading.Thread(target=watch, daemon=True).start()
signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
try:
    sys.exit(child.wait())
finally:
    stop()
"""


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def capture(args: list[str], timeout: int = 120) -> str:
    return subprocess.check_output(
        args, cwd=REPO, stderr=subprocess.STDOUT, text=True, timeout=timeout
    ).strip()


def port_open() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 8080), timeout=1):
            return True
    except OSError:
        return False


def profile_args(server: str, model_path: str, profile: str) -> list[str]:
    args = [
        server,
        "--model",
        model_path,
        "--alias",
        MODEL,
        "--host",
        "127.0.0.1",
        "--port",
        "8080",
        "--ctx-size",
        "16384",
        "--n-gpu-layers",
        "99",
        "--threads",
        "4",
        "--temp",
        "0.0",
        "--reasoning-budget",
        "0",
    ]
    if profile == "marketing-profile":
        args += ["-np", "1", "--jinja", "--no-mmproj", "--no-webui"]
    elif profile != "reasoning-only":
        raise ValueError("Unknown profile")
    return args


@contextlib.contextmanager
def running_server(
    wsl: list[str], args: list[str], folder: Path, deadline: float
) -> Iterator[None]:
    if port_open():
        raise RuntimeError(
            "Port 8080 is already occupied; no existing server was touched."
        )
    folder.mkdir()
    write_json(folder / "profile.json", {"argv": args})
    with (folder / "server.log").open("wb") as log:
        proc = subprocess.Popen(
            wsl + ["python3", "-c", SUPERVISOR, *args],
            stdin=subprocess.PIPE,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            startup_deadline = min(deadline, time.monotonic() + 180)
            while time.monotonic() < startup_deadline:
                if proc.poll() is not None:
                    raise RuntimeError("Server exited; inspect the private server log.")
                try:
                    with opener.open(URL + "/v1/models", timeout=2) as response:
                        if any(m["id"] == MODEL for m in json.load(response)["data"]):
                            break
                except (OSError, ValueError, KeyError):
                    pass
                time.sleep(1)
            else:
                raise TimeoutError("Server startup deadline")
            yield
        finally:
            if proc.stdin is not None:
                proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=10)
                raise RuntimeError(
                    "Supervisor shutdown failed; verify owned server cleanup."
                )
            if port_open():
                raise RuntimeError("Port still occupied after owned server shutdown.")


def execute(argv: list[str], env: dict[str, str], deadline: float, log: Path) -> None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Diagnostic deadline")
    with log.open("wb") as stream:
        subprocess.run(
            argv,
            cwd=REPO,
            env=env,
            stdout=stream,
            stderr=subprocess.STDOUT,
            timeout=remaining,
            check=True,
        )


def public_summary(summary: dict[str, Any]) -> dict[str, Any]:
    # Only fixed counters and timings; never raw messages, evidence, paths or errors.
    keys = (
        "cases",
        "errors",
        "exact",
        "intent_exact",
        "order_exact",
        "review",
        "required_review_cases",
        "missed_required_reviews",
        "unsafe_without_review",
        "correct_with_review",
        "input_tokens",
        "output_tokens",
        "case_latency_seconds",
    )
    result = {key: summary[key] for key in keys}
    valid = result["cases"] - result["errors"]
    result["valid_predictions"] = valid
    result["conditional_exact_accuracy"] = result["exact"] / valid if valid else None
    return result


def direct(
    name: str,
    folder: Path,
    env: dict[str, str],
    deadline: float,
    *,
    capture_extraction: bool = False,
) -> dict[str, Any]:
    data = ROOT / "fixtures" / f"{name}.v2.jsonl"
    report = folder / name
    argv = [
        sys.executable,
        "-m",
        "scripts.evaluate",
        str(data),
        "--model",
        MODEL,
        "--allow-paid-api",
        "--report-dir",
        str(report),
    ]
    bounded = name in FULL_SUITES or name == PAIRED_SUITE
    if bounded:
        if not capture_extraction:
            raise ValueError("Full suites require synthetic capture")
        argv = [
            sys.executable,
            "-m",
            "benchmarks.orders.bounded_direct",
            name,
            str(report),
        ]
        if name == PAIRED_SUITE:
            argv.append("--ambiguity-candidate")
    elif capture_extraction:
        argv.append("--capture-synthetic-extractions")
    execute(
        argv,
        env,
        deadline,
        folder / f"{name}.log",
    )
    summary = read_json(report / "summary.json")
    if summary["provider"] != "llama_cpp" or summary["model"] != MODEL:
        raise RuntimeError("Unexpected provider or model in report")
    if summary["dataset_sha256"] != sha(data):
        raise RuntimeError("Unexpected dataset hash in report")
    version = "1.3"
    if env["TASK_INSTRUCTIONS_FILE"]:
        content = (
            Path(env["TASK_INSTRUCTIONS_FILE"]).read_text(encoding="utf-8").strip()
        )
        version += "+" + hashlib.sha256(content.encode("utf-8")).hexdigest()
    if summary["prompt_version"] != version:
        raise RuntimeError("Unexpected prompt version in report")
    result = public_summary(summary)
    if bounded:
        result.update(
            evaluation_status=summary["evaluation_status"],
            planned_cases=summary["planned_cases"],
        )
    return result


def prepare_catalog(out: Path) -> Path:
    from openpyxl import load_workbook

    from scripts.demo import create_examples

    data = out / "data"
    create_examples(data)
    workbook = load_workbook(data / "catalog.xlsx", read_only=True)
    try:
        cells = list(workbook["Catalogo"].values)
    finally:
        workbook.close()
    digest = hashlib.sha256(
        json.dumps(cells, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if digest != CATALOG_HASH:
        raise RuntimeError("Synthetic catalog differs from the original baseline")
    return data


def prepare_environment(
    out: Path,
    *,
    clarify: bool = False,
    ambiguity: bool = False,
) -> dict[str, str]:
    instructions = AMBIGUITY if ambiguity else CLARIFICATION if clarify else None
    data = prepare_catalog(out)
    for filename in ("isolated.env", "isolated.toml"):
        (out / filename).write_text("", encoding="utf-8")
    env = dict(os.environ)
    env.update(
        {
            "MEP_ENV_FILE": str(out / "isolated.env"),
            "MEP_PIPELINE_FILE": str(out / "isolated.toml"),
            "DATA_DIR": str(data),
            "MAPPING_FILE": str(REPO / "config" / "mapping.json"),
            "AI_PROVIDER": "llama_cpp",
            "AI_MODEL": MODEL,
            "AI_BASE_URL": URL + "/v1",
            "AI_API_KEY": "",
            "OPENAI_API_KEY": "",
            "OPENAI_FALLBACK_MODEL": "",
            "AI_TIMEOUT_SECONDS": "120",
            "TASK_INSTRUCTIONS_FILE": str(instructions) if instructions else "",
            "DEMO_MODE": "0",
            "AUTO_ACCEPT": "0",
            "TIMEZONE": "Europe/Madrid",
            "AI_DAILY_CALL_LIMIT": "0",
            "AI_MONTHLY_CALL_LIMIT": "0",
            "AI_DAILY_TOKEN_LIMIT": "0",
            "AI_MONTHLY_TOKEN_LIMIT": "0",
            "PYTHONPATH": str(REPO),
        }
    )
    check = (
        "from app.settings import Settings; s=Settings.from_env(); "
        "assert (s.ai_provider,s.model,s.ai_base_url,s.max_output_tokens,"
        "s.ai_timeout_seconds,s.fallback,s.extra_instructions,s.auto_accept,s.demo)"
        "==('llama_cpp','qwen3.5-4b','http://127.0.0.1:8080/v1',2000,120,'',"
        + repr(instructions.read_text(encoding="utf-8").strip() if instructions else "")
        + ",False,False); "
        "s.validate_provider()"
    )
    subprocess.run(
        [sys.executable, "-c", check], cwd=REPO, env=env, check=True, timeout=30
    )
    return env


def verify_fixtures() -> None:
    manifest = read_json(ROOT / "dataset-hashes.json")
    for filename, expected in manifest.items():
        if sha(ROOT / "fixtures" / filename) != expected:
            raise RuntimeError(f"Fixture hash mismatch: {filename}")


def verify_source(
    candidate: bool, review_guard: bool = False, observability: bool = False
) -> None:
    paths = [
        "app",
        "scripts",
        "config",
        "requirements.txt",
        "requirements-dev.txt",
        "constraints.txt",
        "pyproject.toml",
    ]
    if observability:
        changed = capture(
            ["git", "diff", "--name-only", REVIEW_REVISION, "HEAD", "--", *paths]
        )
        if set(changed.splitlines()) != set(OBSERVABILITY_BLOBS):
            raise RuntimeError(
                "Unexpected source diff for the observability candidate."
            )
        for path, expected in OBSERVABILITY_BLOBS.items():
            if capture(["git", "rev-parse", f"HEAD:{path}"]) != expected:
                raise RuntimeError(f"Unexpected source blob: {path}")
        return
    if review_guard:
        changed = capture(
            ["git", "diff", "--name-only", ALIAS_REVISION, "HEAD", "--", *paths]
        )
        if set(changed.splitlines()) != set(REVIEW_GUARD_BLOBS):
            raise RuntimeError(
                "Unexpected production diff for the review-guard candidate."
            )
        for path, expected in REVIEW_GUARD_BLOBS.items():
            if capture(["git", "rev-parse", f"HEAD:{path}"]) != expected:
                raise RuntimeError(f"Unexpected source blob: {path}")
        return
    if not candidate:
        subprocess.run(
            ["git", "diff", "--quiet", BASELINE, "HEAD", "--", *paths],
            cwd=REPO,
            check=True,
        )
        return
    changed = capture(["git", "diff", "--name-only", BASELINE, "HEAD", "--", *paths])
    if changed.splitlines() != ["app/domain.py"]:
        raise RuntimeError("Unexpected production diff for the unit-alias candidate.")
    original = capture(["git", "show", f"{BASELINE}:app/domain.py"])
    anchor = '    "bolsas": "bolsa",\n'
    additions = (
        '    "docena": "docena",\n'
        '    "docenas": "docena",\n'
        '    "lata": "lata",\n'
        '    "latas": "lata",\n'
    )
    actual = (REPO / "app" / "domain.py").read_text(encoding="utf-8").strip()
    if original.count(anchor) != 1 or actual != original.replace(
        anchor, anchor + additions
    ):
        raise RuntimeError(
            "Unit-alias candidate contains additional production changes."
        )


def verify_ambiguity_source() -> None:
    subprocess.run(
        [
            "git",
            "diff",
            "--quiet",
            DATE_REVISION,
            "HEAD",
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
        ],
        cwd=REPO,
        check=True,
    )
    if (
        capture(
            [
                "git",
                "hash-object",
                "--path=benchmarks/orders/action-ambiguity-v1.txt",
                str(AMBIGUITY),
            ]
        )
        != AMBIGUITY_BLOB
    ):
        raise ValueError("Unexpected ambiguity candidate instructions")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=int, default=30, choices=range(1, 31))
    parser.add_argument("--distribution", default="Ubuntu")
    parser.add_argument("--server", help="Optional absolute WSL llama-server path")
    parser.add_argument("--gguf", help="Optional absolute WSL GGUF path")
    parser.add_argument("--check-fixtures", action="store_true")
    experiment = parser.add_mutually_exclusive_group()
    experiment.add_argument("--unit-alias-candidate", action="store_true")
    experiment.add_argument("--review-guard-candidate", action="store_true")
    experiment.add_argument("--observability-candidate", action="store_true")
    experiment.add_argument("--clarification-candidate", action="store_true")
    experiment.add_argument("--full-suite", choices=FULL_SUITES)
    experiment.add_argument("--runtime-probe", action="store_true")
    experiment.add_argument("--ambiguity-candidate", action="store_true")
    args = parser.parse_args()
    if (args.runtime_probe or args.ambiguity_candidate) and args.minutes > 10:
        parser.error(
            "Bounded paired diagnostics require a limit of at most 10 minutes."
        )
    clarify = (
        args.clarification_candidate
        or args.full_suite is not None
        or args.runtime_probe
        or args.ambiguity_candidate
    )
    capture_trace = args.observability_candidate or clarify
    candidate = (
        args.unit_alias_candidate or args.review_guard_candidate or capture_trace
    )
    verify_fixtures()
    if args.check_fixtures:
        print("Frozen fixture hashes verified.")
        return
    if os.name != "nt":
        raise SystemExit("Live diagnostic requires the original Windows/WSL setup.")
    if capture(["git", "status", "--porcelain"]):
        raise SystemExit("Expected a clean checkout before the run.")
    if args.ambiguity_candidate:
        verify_ambiguity_source()
    elif args.full_suite or args.runtime_probe:
        subprocess.run(
            [
                "git",
                "diff",
                "--quiet",
                DIRECTION_REVISION,
                "HEAD",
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
            ],
            cwd=REPO,
            check=True,
        )
    else:
        verify_source(
            args.unit_alias_candidate, args.review_guard_candidate, capture_trace
        )
    head = capture(["git", "rev-parse", "HEAD"])
    if port_open():
        raise SystemExit("Port 8080 occupied; no existing server touched.")
    wsl = ["wsl.exe", "-d", args.distribution, "--exec"]
    home = capture(
        wsl + ["python3", "-c", "from pathlib import Path; print(Path.home())"]
    )
    server = (
        args.server or home + "/.local/share/mwa/llama.cpp/build-mwa/bin/llama-server"
    )
    gguf = args.gguf or (
        home + "/.cache/huggingface/hub/models--ggml-org--Qwen3.5-4B-GGUF/"
        "snapshots/8d43d974efc48399cb58957ad49c8b26bf5a109c/Qwen3.5-4B-Q4_K_M.gguf"
    )
    if capture(wsl + ["sha256sum", gguf], timeout=300).split()[0] != MODEL_HASH:
        raise SystemExit("GGUF hash mismatch; no inference performed.")
    if BUILD not in capture(wsl + [server, "--version"]):
        raise SystemExit("llama.cpp build mismatch; no inference performed.")
    out = (
        REPO / "data" / "order-benchmark" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    )
    out.mkdir(parents=True)
    sys.path.insert(0, str(REPO))
    env = prepare_environment(out, clarify=clarify, ambiguity=args.ambiguity_candidate)
    status: dict[str, Any] = {
        "source_revision": head if candidate else BASELINE,
        "benchmark_revision": head,
        "model": MODEL,
        "gguf_sha256": MODEL_HASH,
        "llama_cpp_commit": BUILD,
        "context_size": 16384,
        "gpu_layers": 99,
        "threads": 4,
        "temperature": 0.0,
        "max_output_tokens": 2000,
        "timeout_seconds": 120,
        "minute_limit": args.minutes,
        "cloud_calls": 0,
        "holdout_used": False,
        "stages": {},
        "status": "running",
    }
    if candidate:
        status["experiment"] = (
            "review-guard-candidate"
            if args.review_guard_candidate
            else "unit-alias-candidate"
        )
        status["baseline_source_revision"] = BASELINE
    if args.review_guard_candidate:
        status["comparison_source_revision"] = ALIAS_REVISION
    if args.observability_candidate:
        status["experiment"] = "observability-candidate"
        status["comparison_source_revision"] = REVIEW_REVISION
    if clarify:
        status["experiment"] = "clarification-candidate"
        status["comparison_source_revision"] = (
            "8b423d55ef7eb42aeeaeda3cd930eb8c8c7a6d7b"
        )
        content = (
            Path(env["TASK_INSTRUCTIONS_FILE"]).read_text(encoding="utf-8").strip()
        )
        status["prompt_version"] = (
            "1.3+" + hashlib.sha256(content.encode("utf-8")).hexdigest()
        )
    if args.full_suite:
        status["experiment"] = "full-direct-candidate"
        status["suite"] = args.full_suite
        status["comparison_source_revision"] = DIRECTION_REVISION
    if args.runtime_probe:
        status["experiment"] = "runtime-probe-v1"
        status["comparison_source_revision"] = DIRECTION_REVISION
    if args.ambiguity_candidate:
        status["experiment"] = "ambiguity-candidate-v1"
        status["comparison_source_revision"] = DATE_REVISION
        status["suite"] = PAIRED_SUITE
    deadline = time.monotonic() + args.minutes * 60
    try:
        if not candidate:
            folder = out / "reasoning-only"
            try:
                with running_server(
                    wsl, profile_args(server, gguf, "reasoning-only"), folder, deadline
                ):
                    status["stages"]["reasoning-only-smoke"] = direct(
                        "local-smoke-3", folder, env, deadline
                    )
            except (RuntimeError, subprocess.CalledProcessError) as exc:
                if port_open():
                    raise
                status["stages"]["reasoning-only-smoke"] = {
                    "status": "failed",
                    "error_type": type(exc).__name__,
                }
        folder = out / "marketing-profile"
        with running_server(
            wsl, profile_args(server, gguf, "marketing-profile"), folder, deadline
        ):
            smoke = direct(
                "local-smoke-3",
                folder,
                env,
                deadline,
                capture_extraction=capture_trace,
            )
            status["stages"]["marketing-smoke"] = smoke
            if smoke["valid_predictions"] != smoke["cases"]:
                status["status"] = "blocked: marketing profile smoke"
                return
            if args.runtime_probe:
                execute(
                    [
                        sys.executable,
                        "-m",
                        "benchmarks.orders.runtime_probe",
                        str(folder / "runtime-probe"),
                        "--distribution",
                        args.distribution,
                    ],
                    env,
                    deadline,
                    folder / "runtime-probe.log",
                )
                status["stages"]["runtime-probe"] = read_json(
                    folder / "runtime-probe" / "summary.json"
                )
                status["status"] = (
                    "completed bounded probe"
                    if status["stages"]["runtime-probe"]["status"] == "complete"
                    else "partial or blocked bounded probe"
                )
                return
            if args.full_suite or args.ambiguity_candidate:
                suite = PAIRED_SUITE if args.ambiguity_candidate else args.full_suite
                status["stages"][suite] = direct(
                    suite, folder, env, deadline, capture_extraction=True
                )
                status["status"] = (
                    "completed paired diagnostic"
                    if status["stages"][suite]["evaluation_status"] == "complete"
                    else "stopped: consecutive errors"
                )
                return
            for name in ("paired-local-legacy-16", "paired-local-expanded-23"):
                result = direct(
                    name,
                    folder,
                    env,
                    deadline,
                    capture_extraction=capture_trace,
                )
                status["stages"][name] = result
                if not result["valid_predictions"]:
                    status["status"] = "blocked: repeated inference failures"
                    return
            execute(
                [
                    sys.executable,
                    str(ROOT / "worker.py"),
                    str(folder / "worker"),
                    *(["--clarification"] if args.clarification_candidate else []),
                ],
                env,
                deadline,
                folder / "worker.log",
            )
            status["stages"]["worker"] = public_summary(
                read_json(folder / "worker" / "summary.json")
            )
            if candidate:
                status["stages"]["unit-alias-focus-9"] = direct(
                    "unit-alias-focus-9",
                    folder,
                    env,
                    deadline,
                    capture_extraction=capture_trace,
                )
            status["status"] = "completed paired diagnostic"
    except (TimeoutError, subprocess.TimeoutExpired):
        status["status"] = "deadline or startup timeout"
    except Exception as exc:
        status["status"] = "blocked"
        status["error_type"] = type(exc).__name__
        raise
    finally:
        status["port_8080_closed"] = not port_open()
        status["checkout_clean"] = not bool(capture(["git", "status", "--porcelain"]))
        write_json(out / "public-summary.json", status)
        print(f"Private run directory: {out}")
        print(json.dumps(status, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
