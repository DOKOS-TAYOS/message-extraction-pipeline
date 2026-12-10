"""Offline acceptance of the model-free PCM decoder runtime."""

import importlib.util
import io
import subprocess
import sys
import wave
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    fixture = root / "tests" / "fixtures" / "synthetic-voice.ogg"
    worker = root / "app" / "audio_worker.py"
    assert importlib.util.find_spec("faster_whisper") is None
    assert importlib.util.find_spec("sherpa_onnx") is None
    command = [sys.executable, "-I", str(worker), "--decode-wav"]
    result = subprocess.run(
        command, input=fixture.read_bytes(), capture_output=True, timeout=30, check=True
    )
    with wave.open(io.BytesIO(result.stdout), "rb") as file:
        assert file.getnchannels() == 1
        assert file.getsampwidth() == 2
        assert file.getframerate() == 16_000
        assert 16_000 < file.getnframes() < 32_000
    invalid = subprocess.run(
        command, input=b"invalid audio", capture_output=True, timeout=30, check=False
    )
    assert invalid.returncode != 0 and not invalid.stdout
    print("Decoder-only runtime: canonical PCM and invalid-input rejection passed")


if __name__ == "__main__":
    main()
