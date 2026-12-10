"""Test Cohere long-note coverage and silence rejection on synthetic PCM only."""

import argparse
from pathlib import Path

import numpy as np

from app.audio_agreement import agreement_tokens
from app.audio_worker import decode_ogg, load_transcriber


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
    expected = agreement_tokens("Dos cajas de leche")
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
