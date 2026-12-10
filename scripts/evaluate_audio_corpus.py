"""Evaluate installed local CPU ASR models on a caller-supplied Ogg corpus."""

import argparse
import csv
import hashlib
import json
import math
import os
import re
import subprocess
import time
from pathlib import Path

PROFILES = ("raw", "standard", "denoise", "dehum")
CONDITIONS = (
    "original",
    "quiet",
    "noise_10dB",
    "noise_0dB",
    "white_10dB",
    "white_10dB_fft",
    "white_10dB_deepfilter",
    "white_0dB",
    "white_0dB_fft",
    "white_0dB_deepfilter",
)
MAX_BYTES = 4 * 1024 * 1024


def tokens(text: str) -> list[str]:
    """Lexical WER: preserve decimal quantities; do not infer semantic equality."""
    return re.findall(r"\d+(?:[,.]\d+)?|[^\W\d_]+", text.casefold(), re.UNICODE)


def csv_text(text: str) -> str:
    """Prevent a spreadsheet from evaluating reference or ASR text as a formula."""
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(
        ("\t", "\r", "\n")
    ):
        return "'" + text
    return text


def distance(reference: list[str], hypothesis: list[str]) -> int:
    row = list(range(len(hypothesis) + 1))
    for i, word in enumerate(reference, 1):
        new = [i]
        for j, other in enumerate(hypothesis, 1):
            new.append(min(row[j] + 1, new[-1] + 1, row[j - 1] + (word != other)))
        row = new
    return row[-1]


def installed_models(runtime: Path) -> list[tuple[str, str, Path]]:
    catalog = runtime / "catalog.json"
    if not catalog.is_file():
        directory = (runtime / "model").resolve(strict=True)
        engine = (
            "parakeet" if (directory / "encoder.int8.onnx").is_file() else "whisper"
        )
        return [(engine, engine, directory)]
    entries = json.loads(catalog.read_text(encoding="utf-8"))
    result = []
    names = set()
    for entry in entries:
        name, engine = entry["id"], entry["engine"]
        if (
            not re.fullmatch(r"[a-z0-9-]+", name)
            or name in names
            or engine not in {"whisper", "parakeet", "cohere"}
        ):
            raise ValueError("Invalid local model catalog")
        names.add(name)
        directory = runtime / "models" / name
        if not directory.is_dir() and len(entries) == 1:
            directory = runtime / "model"
        directory = directory.resolve(strict=True)
        if not directory.is_dir() or not directory.is_relative_to(runtime):
            raise ValueError("Model must be inside the local runtime")
        result.append((name, engine, directory))
    return result


def audio_path(root: Path, entry: dict) -> Path:
    relative = Path(entry["path"])
    if relative.is_absolute():
        raise ValueError("Audio path must be relative to the manifest")
    path = (root / relative).resolve(strict=True)
    if not path.is_relative_to(root) or path.suffix.lower() != ".ogg":
        raise ValueError("Audio must be an Ogg file inside the corpus")
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError("Invalid audio file size")
    data = path.read_bytes()
    if not data.startswith(b"OggS"):
        raise ValueError("Not an Ogg container")
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError("Audio SHA-256 mismatch")
    return path


def load_corpus(manifest: Path, conditions: list[str]) -> list[dict]:
    root = manifest.parent.resolve(strict=True)
    recordings = json.loads(manifest.read_text(encoding="utf-8"))["recordings"]
    if not isinstance(recordings, list) or not 0 < len(recordings) <= 500:
        raise ValueError("A corpus must have 1–500 recordings")
    seen = set()
    for rec in recordings:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", rec["id"]) or rec["id"] in seen:
            raise ValueError("Recording IDs must be unique and safe")
        seen.add(rec["id"])
        duration = rec["duration_seconds"]
        if (
            type(duration) not in {int, float}
            or not math.isfinite(duration)
            or not 0 < duration <= 120
            or not isinstance(rec["reference"], str)
            or not 0 < len(rec["reference"]) <= 100_000
            or not tokens(rec["reference"])
        ):
            raise ValueError("Invalid recording duration or reference")
        for condition in conditions:
            audio_path(root, rec["variants"][condition])
    return recordings


def local_environment() -> dict[str, str]:
    env = {
        k: os.environ[k]
        for k in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "TMPDIR")
        if k in os.environ
    }
    env.update(
        HF_HUB_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        TRANSFORMERS_OFFLINE="1",
        CUDA_VISIBLE_DEVICES="",
        OMP_NUM_THREADS="4",
    )
    return env


def run_note(
    command: list[str], audio: bytes, env: dict[str, str]
) -> tuple[str, str, float]:
    started = time.monotonic()
    hypothesis = ""
    status = "ok"
    try:
        result = subprocess.run(
            command,
            input=audio,
            capture_output=True,
            timeout=240,
            env=env,
            check=False,
        )
        if result.returncode:
            status = f"worker_exit_{result.returncode}"
        elif len(result.stdout) > 1_200_010:
            status = "invalid_output"
        else:
            hypothesis = json.loads(result.stdout)
            if not isinstance(hypothesis, str) or not hypothesis.strip():
                hypothesis = ""
                status = "empty_or_invalid"
    except subprocess.TimeoutExpired:
        status = "timeout"
    except (ValueError, UnicodeError, OSError):
        status = "invalid_output_or_runtime"
    return status, hypothesis, time.monotonic() - started


def evaluate(
    manifest: Path,
    runtime: Path,
    out: Path,
    model_names: list[str] | None,
    profiles: list[str],
    conditions: list[str],
) -> None:
    manifest = manifest.resolve(strict=True)
    runtime = runtime.resolve(strict=True)
    records = load_corpus(manifest, conditions)
    python = (
        runtime / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    worker = Path(__file__).resolve().parents[1] / "app" / "audio_worker.py"
    if not python.is_file() or not worker.is_file():
        raise ValueError("Local runtime or worker not found")
    models = installed_models(runtime)
    if model_names:
        if set(model_names) - {model[0] for model in models}:
            raise ValueError("Unknown installed model")
        models = [model for model in models if model[0] in model_names]
    if not models:
        raise ValueError("No installed models")
    if any(engine == "cohere" for _, engine, _ in models) and profiles != ["raw"]:
        raise ValueError("Experimental Cohere evaluation requires the raw profile")
    out.mkdir(parents=True, exist_ok=False)
    env = local_environment()
    fields = [
        "id",
        "model",
        "profile",
        "condition",
        "status",
        "reference",
        "hypothesis",
        "reference_words",
        "edits",
        "wer_lexical",
        "elapsed_seconds",
        "rtf",
        "expected_records",
        "manual_correct",
        "manual_notes",
    ]
    summary = []
    with (out / "detail.csv").open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for name, engine, directory in models:
            for profile in profiles:
                for condition in conditions:
                    errors = words = all_errors = all_words = ok = 0
                    total_time = 0.0
                    command = [
                        str(python),
                        "-I",
                        str(worker),
                        str(directory),
                        "es",
                        engine,
                        "--profile",
                        profile,
                    ]
                    for rec in records:
                        path = audio_path(manifest.parent, rec["variants"][condition])
                        status, hypothesis, elapsed = run_note(
                            command, path.read_bytes(), env
                        )
                        reference = tokens(rec["reference"])
                        edit = (
                            distance(reference, tokens(hypothesis))
                            if status == "ok"
                            else None
                        )
                        if edit is not None:
                            errors += edit
                            words += len(reference)
                            ok += 1
                        all_words += len(reference)
                        all_errors += edit if edit is not None else len(reference)
                        total_time += elapsed
                        writer.writerow(
                            {
                                "id": rec["id"],
                                "model": name,
                                "profile": profile,
                                "condition": condition,
                                "status": status,
                                "reference": csv_text(rec["reference"]),
                                "hypothesis": csv_text(hypothesis),
                                "reference_words": len(reference),
                                "edits": edit,
                                "wer_lexical": round(edit / len(reference), 4)
                                if edit is not None
                                else "",
                                "elapsed_seconds": round(elapsed, 3),
                                "rtf": round(elapsed / rec["duration_seconds"], 3),
                                "expected_records": json.dumps(
                                    rec.get("expected_records", []), ensure_ascii=False
                                ),
                                "manual_correct": "",
                                "manual_notes": "",
                            }
                        )
                        file.flush()
                        print(
                            f"{rec['id']} {name} {profile} {condition}: {status}, {elapsed:.2f}s",
                            flush=True,
                        )
                    summary.append(
                        {
                            "model": name,
                            "profile": profile,
                            "condition": condition,
                            "success": ok,
                            "failed": len(records) - ok,
                            "wer_success_only": round(errors / words, 4)
                            if words
                            else None,
                            "wer_failed_as_empty": round(all_errors / all_words, 4),
                            "total_seconds_including_startup_and_failures": round(
                                total_time, 3
                            ),
                        }
                    )
    (out / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--model", action="append", help="Select installed model IDs")
    parser.add_argument("--profile", action="append", choices=PROFILES)
    parser.add_argument("--condition", action="append", choices=CONDITIONS)
    args = parser.parse_args()
    evaluate(
        args.manifest,
        args.runtime,
        args.out,
        args.model,
        list(dict.fromkeys(args.profile or ["raw"])),
        list(dict.fromkeys(args.condition or ["original"])),
    )


if __name__ == "__main__":
    main()
