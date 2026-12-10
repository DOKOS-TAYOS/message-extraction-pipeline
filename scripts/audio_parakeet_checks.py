"""Check the real optional Parakeet worker and long-note safety on synthetic data."""

import argparse
import re
from pathlib import Path

import numpy as np

from app.audio_worker import (
    PARAKEET_MAX_SAMPLES,
    decode_ogg,
    load_transcriber,
    parakeet_chunks,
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
    # Simulate several utterances in a longer note; pauses are deliberately
    # natural cut points. No customer recording and no external speech API.
    silence = np.zeros(16_000, dtype=np.float32)
    long_note = np.concatenate([np.concatenate((voice, silence))] * 9)
    chunks = parakeet_chunks(long_note)
    assert len(chunks) > 1
    assert all(len(chunk) <= PARAKEET_MAX_SAMPLES for chunk in chunks)
    assert np.array_equal(np.concatenate(chunks), long_note)
    try:
        parakeet_chunks(silence)
    except ValueError:
        pass
    else:
        raise AssertionError("Silent note was accepted")
    try:
        segment_bounds(21 * 16_000, [{"start": 0, "end": 21 * 16_000}])
    except ValueError:
        pass
    else:
        raise AssertionError("Unsplit long speech was accepted")
    recognize = load_transcriber(args.model.resolve(), "parakeet", "es")
    padded_note = np.concatenate((voice, np.zeros(24 * 16_000, dtype=np.float32)))
    padded_text = recognize(padded_note)
    assert re.search(r"\b(dos|2)\b", padded_text.lower()), repr(padded_text)
    assert re.search(r"\bcajas\b", padded_text.lower()), repr(padded_text)
    assert re.search(r"\bleche\b", padded_text.lower()), repr(padded_text)
    text = recognize(voice)
    assert re.search(r"\b(dos|2)\b", text.lower()), repr(text)
    assert re.search(r"\bcajas\b", text.lower()), repr(text)
    assert re.search(r"\bleche\b", text.lower()), repr(text)
    # Verify the full note really decodes, not just the first chunk. This is a
    # synthetic smoke, not a statistical accuracy guarantee.
    long_text = recognize(long_note)
    print(f"Long synthetic note: {len(long_note) / 16000:.2f}s, {len(chunks)} chunks")
    print(f"Transcript: {long_text!r}")
    assert len(re.findall(r"\bleche\b", long_text.lower())) == 9, repr(long_text)
    print("Segmentation, silence rejection and long-note CPU smoke passed.")


if __name__ == "__main__":
    main()
