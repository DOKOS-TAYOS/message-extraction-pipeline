"""Shared deterministic inputs for the historical CPU ASR comparisons."""

from collections.abc import Iterator
from pathlib import Path

import numpy as np

from app.audio_worker import decode_ogg
from scripts.evaluate_audio_corpus import audio_path


def noisy(audio: np.ndarray, seed: int) -> np.ndarray:
    """Fixed 10 dB whole-waveform SNR, with no second lossy codec pass."""
    noise = np.random.default_rng(seed).standard_normal(len(audio)).astype(np.float32)
    signal_energy = float(np.mean(audio.astype(np.float64) ** 2))
    noise_energy = float(np.mean(noise.astype(np.float64) ** 2))
    mixed = audio + noise * np.sqrt(signal_energy / (10 * noise_energy))
    mixed *= min(1.0, 0.95 / max(float(np.max(np.abs(mixed))), 1e-8))
    return mixed.astype(np.float32)


def condition_inputs(
    corpus: Path, records: list[dict]
) -> Iterator[tuple[dict, str, np.ndarray]]:
    """Preserve the historical corpus order, noise seed and waveform pairs."""
    for index, record in enumerate(records):
        waveform = decode_ogg(
            audio_path(corpus, record["variants"]["original"]).read_bytes()
        )
        for condition, audio in (
            ("clean", waveform),
            ("white_10dB", noisy(waveform, 20261210 + index)),
        ):
            yield record, condition, audio
