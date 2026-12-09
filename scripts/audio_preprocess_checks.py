"""Evaluate deterministic local preprocessing against the same synthetic speech."""

import argparse
import json
import time
from pathlib import Path

import numpy as np

from app.audio_worker import (
    AUDIO_PROFILES,
    decode_ogg,
    load_transcriber,
    preprocess_waveform,
    spectral_denoise,
    standard_waveform,
    suppress_mains_hum,
)


def rms(wave: np.ndarray) -> float:
    return float(np.sqrt(np.mean(wave.astype(np.float64) ** 2)))


def check_dsp() -> None:
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 0.025, 48000).astype(np.float32)
    voice = np.zeros_like(noise)
    t = np.arange(16000) / 16000
    voice[16000:32000] = 0.2 * np.sin(2 * np.pi * 440 * t)
    mixed = noise + voice
    processed = spectral_denoise(mixed, [{"start": 16000, "end": 32000}])
    assert len(processed) == len(mixed)
    assert np.isfinite(processed).all()
    assert rms(processed[:12000]) < rms(mixed[:12000])
    # No silence reference must not change the signal.
    assert np.array_equal(
        spectral_denoise(mixed, [{"start": 0, "end": len(mixed)}]), mixed
    )
    centered = standard_waveform(0.01 * mixed + 0.1)
    assert abs(float(centered.mean())) < 1e-6
    assert np.max(np.abs(centered)) <= 0.90 + 1e-6
    for profile in AUDIO_PROFILES:
        try:
            preprocess_waveform(np.array([np.nan], dtype=np.float32), profile)
        except ValueError:
            pass
        else:
            raise AssertionError("Nonfinite input accepted")
    t = np.arange(32000) / 16000
    tone = (0.2 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    hum = (
        0.1 * np.sin(2 * np.pi * 50 * t) + 0.1 * np.sin(2 * np.pi * 60 * t)
    ).astype(np.float32)
    filtered = suppress_mains_hum(tone + hum)
    assert len(filtered) == len(tone)
    assert rms(filtered[1600:-1600] - tone[1600:-1600]) < 0.05 * rms(
        hum[1600:-1600]
    )
    assert np.array_equal(
        suppress_mains_hum(np.zeros(1, dtype=np.float32)), np.zeros(1)
    )
    print("DSP invariants, stationary-noise attenuation and dehum: passed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--engine", choices=["parakeet", "whisper"], default="parakeet")
    args = parser.parse_args()
    check_dsp()
    fixture = (
        Path(__file__).resolve().parents[1]
        / "tests"
        / "fixtures"
        / "synthetic-voice.ogg"
    )
    voice = decode_ogg(fixture.read_bytes())
    rng = np.random.default_rng(123)
    padded = np.pad(voice, (16000, 16000))
    noise = rng.normal(0, 1, len(padded)).astype(np.float32)
    t = np.arange(len(padded)) / 16000
    noise += (0.8 * np.sin(2 * np.pi * 50 * t)).astype(np.float32)
    recognize = load_transcriber(args.model.resolve(), args.engine, "es")
    cases = [("clean", voice), ("quiet", voice * 0.06)]
    for snr in (10, 0):
        # Defined over the active speech waveform, not the added pauses.
        scale = rms(voice) / (rms(noise) * 10 ** (snr / 20))
        mixed = padded + noise * scale
        mixed *= min(1.0, 0.95 / float(np.max(np.abs(mixed))))
        cases.append((f"noise_{snr}dB", mixed))
    for label, audio in cases:
        for profile in AUDIO_PROFILES:
            started = time.monotonic()
            try:
                processed = preprocess_waveform(audio, profile)
                elapsed = time.monotonic() - started
                assert len(processed) == len(audio)
                assert np.isfinite(processed).all()
                text = recognize(processed)
                result = {
                    "case": label,
                    "profile": profile,
                    "transcript": text,
                    "preprocess_seconds": round(elapsed, 4),
                    "total_seconds": round(time.monotonic() - started, 3),
                }
            except ValueError as exc:
                result = {"case": label, "profile": profile, "rejected": str(exc)}
            print(json.dumps(result, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
