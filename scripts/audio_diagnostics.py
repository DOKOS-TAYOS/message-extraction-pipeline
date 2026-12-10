"""Compare decoding parameters on the fixed synthetic fixture, never customer data."""

import argparse
import os
import time
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

from app.audio_worker import SHORT_NOTE_PADDING, decode_ogg, prepare_waveform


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
    padded, use_vad = prepare_waveform(audio)
    assert not use_vad
    assert len(padded) == len(audio) + 2 * SHORT_NOTE_PADDING
    assert np.array_equal(padded[SHORT_NOTE_PADDING:-SHORT_NOTE_PADDING], audio)
    try:
        prepare_waveform(np.zeros(16_000, dtype=np.float32))
    except ValueError:
        print("Short-note silence rejection: passed")
    else:
        raise AssertionError("Silent audio was accepted")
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
    # Exploratory, not an acceptance criterion or production default. Common
    # independent unit names may be useful for a future configurable hint list.
    segments, _ = model.transcribe(
        padded,
        language="es",
        task="transcribe",
        beam_size=5,
        vad_filter=False,
        condition_on_previous_text=False,
        hotwords="unidades, cajas, paquetes, litros, kilos, piezas, horas, minutos",
    )
    print("optional-vocabulary:", repr("".join(s.text for s in segments).strip()))


if __name__ == "__main__":
    main()
