"""Exercise the actual isolated Cohere worker on a public synthetic fixture."""

import argparse
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from app.audio_agreement import agreement_tokens


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    args = parser.parse_args()
    runtime = args.runtime.resolve(strict=True)
    python = (
        runtime / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    model = runtime / "models" / "cohere-nano"
    root = Path(__file__).resolve().parents[1]
    fixture = root / "tests" / "fixtures" / "synthetic-voice.ogg"
    data = fixture.read_bytes()
    if hashlib.sha256(data).hexdigest() != (
        "f83ba4a587f9b4d783931e70c080cfde02733d49368757c8b82e13e0457aa07b"
    ):
        raise ValueError("Synthetic fixture integrity check failed")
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
    started = time.monotonic()
    result = subprocess.run(
        [
            str(python),
            "-I",
            str(root / "app" / "audio_worker.py"),
            str(model),
            "es",
            "cohere",
            "--profile",
            "raw",
        ],
        input=data,
        stdout=subprocess.PIPE,
        env=env,
        timeout=240,
        check=True,
    )
    text = json.loads(result.stdout)
    print(f"Synthetic worker output: {ascii(text)}")
    if not isinstance(text, str) or agreement_tokens(text) != agreement_tokens(
        "Dos cajas de leche"
    ):
        raise ValueError("Synthetic Cohere quantity/unit/product check failed")
    elapsed = time.monotonic() - started
    print(f"Cohere isolated worker smoke passed in {elapsed:.2f}s")


if __name__ == "__main__":
    main()
