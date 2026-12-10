"""Offline equivalence checks run in the actual comparison runtime."""

import hashlib
import importlib.util
import unittest
from pathlib import Path


@unittest.skipUnless(
    importlib.util.find_spec("numpy") and importlib.util.find_spec("av"),
    "Requires optional audio comparison dependencies",
)
class ResearchInputsTest(unittest.TestCase):
    def test_seed_and_condition_order(self) -> None:
        import numpy as np

        from app.audio_worker import decode_ogg
        from scripts.audio_research_inputs import condition_inputs

        fixture = (
            Path(__file__).resolve().parent / "fixtures" / "synthetic-voice.ogg"
        )
        data = fixture.read_bytes()
        entry = {"path": fixture.name, "sha256": hashlib.sha256(data).hexdigest()}
        records = [
            {"id": name, "variants": {"original": entry}} for name in ("a", "b")
        ]
        waveform = decode_ogg(data)
        pairs = list(condition_inputs(fixture.parent, records))
        self.assertEqual(
            [(record["id"], condition) for record, condition, _ in pairs],
            [("a", "clean"), ("a", "white_10dB"), ("b", "clean"), ("b", "white_10dB")],
        )
        for index in range(2):
            np.testing.assert_array_equal(pairs[2 * index][2], waveform)
            noise = (
                np.random.default_rng(20261210 + index)
                .standard_normal(len(waveform))
                .astype(np.float32)
            )
            signal_energy = float(np.mean(waveform.astype(np.float64) ** 2))
            noise_energy = float(np.mean(noise.astype(np.float64) ** 2))
            expected = waveform + noise * np.sqrt(signal_energy / (10 * noise_energy))
            expected *= min(1.0, 0.95 / max(float(np.max(np.abs(expected))), 1e-8))
            np.testing.assert_array_equal(
                pairs[2 * index + 1][2], expected.astype(np.float32)
            )
