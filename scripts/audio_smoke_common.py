"""Shared mechanics for offline audio qualification entry points."""

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from app.audio_environment import local_environment


def runtime_python(runtime: Path) -> Path:
    return (
        runtime / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )


def synthetic_fixture() -> bytes:
    root = Path(__file__).resolve().parents[1]
    fixture = root / "tests" / "fixtures" / "synthetic-voice.ogg"
    data = fixture.read_bytes()
    if hashlib.sha256(data).hexdigest() != (
        "f83ba4a587f9b4d783931e70c080cfde02733d49368757c8b82e13e0457aa07b"
    ):
        raise ValueError("Synthetic fixture integrity check failed")
    return data


def run_synthetic(
    runtime: Path, model: Path, engine: str, profile: str
) -> tuple[object, float]:
    data = synthetic_fixture()
    root = Path(__file__).resolve().parents[1]
    env = local_environment()
    started = time.monotonic()
    result = subprocess.run(
        [
            str(runtime_python(runtime)),
            "-I",
            str(root / "app" / "audio_worker.py"),
            str(model),
            "es",
            engine,
            "--profile",
            profile,
        ],
        input=data,
        stdout=subprocess.PIPE,
        env=env,
        timeout=240,
        check=True,
    )
    return json.loads(result.stdout), started


def no_reservation() -> None:
    raise AssertionError("Local-only contrast must not reserve a remote call")


def no_usage(model: str, usage: dict[str, int]) -> None:
    raise AssertionError("Local-only contrast must not record cloud usage")
