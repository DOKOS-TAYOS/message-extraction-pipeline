"""Compare decoding parameters on the fixed synthetic fixture, never customer data."""

import argparse
import os
import time
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

from app.audio_worker import decode_ogg


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    args = parser.parse_args()
    model_dir = args.model.resolve(strict=True)
    fixture = (
        Path(__file__).resolve().parents[1]
        / "tests"
        / "fixtures"
        / "synthetic-voice.ogg"
    )
    audio = decode_ogg(fixture.read_bytes())
    print(f"Fixture: {len(audio) / 16000:.3f}s, peak={np.max(np.abs(audio)):.3f}")
    model = WhisperModel(
        str(model_dir),
        device="cpu",
        compute_type="int8",
        cpu_threads=min(4, os.cpu_count() or 2),
        num_workers=1,
        local_files_only=True,
    )
    padded = np.pad(audio, (6400, 6400))
    prompt = "Transcripción literal en español de un mensaje de voz."
    cases = (
        ("production", audio, True, None, 5),
        ("no-vad", audio, False, None, 5),
        ("padding", padded, False, None, 5),
        ("padding-vad", padded, True, None, 5),
        ("padding-context", padded, False, prompt, 5),
        ("padding-wide-beam", padded, False, None, 10),
    )
    for name, waveform, vad, initial_prompt, beam in cases:
        started = time.monotonic()
        segments, _ = model.transcribe(
            waveform,
            language="es",
            task="transcribe",
            beam_size=beam,
            vad_filter=vad,
            condition_on_previous_text=False,
            initial_prompt=initial_prompt,
        )
        text = "".join(segment.text for segment in segments).strip()
        print(f"{name}: {text!r} ({time.monotonic() - started:.2f}s)")


if __name__ == "__main__":
    main()
