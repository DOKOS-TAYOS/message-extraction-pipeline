"""Offline equivalence checks for shared comparison inputs."""

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("av")

from scripts import audio_research_inputs as inputs  # noqa: E402


def test_research_noise_is_reproducible() -> None:
    waveform = np.linspace(-0.2, 0.2, 160, dtype=np.float32)
    seed = 20261210
    noise = np.random.default_rng(seed).standard_normal(len(waveform)).astype(np.float32)
    signal_energy = float(np.mean(waveform.astype(np.float64) ** 2))
    noise_energy = float(np.mean(noise.astype(np.float64) ** 2))
    expected = waveform + noise * np.sqrt(signal_energy / (10 * noise_energy))
    expected *= min(1.0, 0.95 / max(float(np.max(np.abs(expected))), 1e-8))
    assert np.array_equal(inputs.noisy(waveform, seed), expected.astype(np.float32))
