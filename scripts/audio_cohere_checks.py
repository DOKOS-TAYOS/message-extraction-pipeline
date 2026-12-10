"""Test Cohere long-note coverage and silence rejection on synthetic PCM only."""

import argparse
from pathlib import Path

import numpy as np

from app.audio_agreement import agreement_tokens
from app.audio_worker import (
    PARAKEET_MAX_SAMPLES,
    SHORT_NOTE_SAMPLES,
    decode_ogg,
    load_transcriber,
    segment_bounds,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    args = parser.parse_args()
    fixture = (
        Path(__file__).resolve().parents[1]
        / "tests"
        / "fixtures"
        / "synthetic-voice.ogg"
    )
    voice = decode_ogg(fixture.read_bytes())
    silence = np.zeros(16_000, dtype=np.float32)
    recognize = load_transcriber(args.model.resolve(strict=True), "cohere", "es")
    try:
        recognize(silence)
    except ValueError:
        pass
    else:
        raise AssertionError("Silent note was accepted")
    # The target is soft: never cut continuous speech just to meet five seconds.
    rate = 16_000
    spans = [{"start": 0, "end": 8 * rate}, {"start": 9 * rate, "end": 12 * rate}]
    bounds = segment_bounds(12 * rate, spans, target_samples=SHORT_NOTE_SAMPLES)
    assert bounds == [(0, 8 * rate + rate // 2), (8 * rate + rate // 2, 12 * rate)]
    try:
        segment_bounds(
            PARAKEET_MAX_SAMPLES + 1,
            [{"start": 0, "end": PARAKEET_MAX_SAMPLES + 1}],
            target_samples=SHORT_NOTE_SAMPLES,
        )
    except ValueError:
        pass
    else:
        raise AssertionError("Over-limit continuous speech was accepted")
    expected = agreement_tokens("Dos cajas de leche")
    # Long silence is not long continuous speech; never lose detected speech.
    for spans in (
        [{"start": 0, "end": 5 * rate}],
        [{"start": 25 * rate, "end": 30 * rate}],
        [{"start": 0, "end": 3 * rate}, {"start": 57 * rate, "end": 60 * rate}],
    ):
        bounds = segment_bounds(60 * rate, spans, target_samples=SHORT_NOTE_SAMPLES)
        assert all(end - start <= PARAKEET_MAX_SAMPLES for start, end in bounds)
        assert all(
            any(start <= span["start"] and span["end"] <= end for start, end in bounds)
            for span in spans
        )
    long_silence = np.concatenate((np.zeros(24 * rate, dtype=np.float32), voice))
    assert agreement_tokens(recognize(long_silence)) == expected
    failed = []
    for count in (9, 25):
        # Repeated known speech tests coverage, not representative ASR accuracy.
        audio = np.tile(np.concatenate((voice, silence)), count)
        text = recognize(audio)
        tokens = agreement_tokens(text)
        exact = tokens == expected * count
        print(
            f"Synthetic {len(audio) / 16000:.2f}s: {count} expected phrases; "
            f"{tokens.count('#2')} quantities, {tokens.count('cajas')} units, "
            f"{tokens.count('leche')} products; exact={exact}"
        )
        if not exact:
            print(f"Synthetic output: {ascii(text)}")
            failed.append(count)
    if failed:
        raise AssertionError(f"Long synthetic coverage mismatch: {failed}")
    print("Cohere long-note and silence checks passed.")


if __name__ == "__main__":
    main()
