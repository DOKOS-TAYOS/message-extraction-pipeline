"""Run the real local CPU transcriber against a short, synthetic Spanish fixture."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--engine", choices=["whisper", "parakeet"], default="whisper")
    parser.add_argument(
        "--profile", choices=["raw", "standard", "denoise", "dehum"], default="raw"
    )
    args = parser.parse_args()
    runtime = args.runtime.resolve(strict=True)
    python = (
        runtime / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    root = Path(__file__).resolve().parents[1]
    fixture = root / "tests" / "fixtures" / "synthetic-voice.ogg"
    data = fixture.read_bytes()
    if hashlib.sha256(data).hexdigest() != (
        "f83ba4a587f9b4d783931e70c080cfde02733d49368757c8b82e13e0457aa07b"
    ):
        raise SystemExit("Synthetic fixture integrity check failed.")
    env = {
        key: os.environ[key]
        for key in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "TMPDIR")
        if key in os.environ
    }
    env.update(
        {
            "HF_HUB_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "CUDA_VISIBLE_DEVICES": "",
            "OMP_NUM_THREADS": "4",
        }
    )
    start = time.monotonic()
    result = subprocess.run(
        [
            str(python),
            "-I",
            str(root / "app" / "audio_worker.py"),
            str(runtime / "model"),
            "es",
            args.engine,
            "--profile",
            args.profile,
        ],
        input=data,
        stdout=subprocess.PIPE,
        env=env,
        timeout=240,
        check=True,
    )
    text = json.loads(result.stdout)
    if (
        not isinstance(text, str)
        or not re.search(r"\b(dos|2)\b", text.lower())
        or not re.search(r"\bcajas\b", text.lower())
        or not re.search(r"\bleche\b", text.lower())
    ):
        raise SystemExit(f"Synthetic voice recognition mismatch: {text!r}")
    print(
        f"CPU audio smoke passed in {time.monotonic() - start:.2f} seconds "
        f"(synthetic input: {text!r})."
    )


if __name__ == "__main__":
    main()
