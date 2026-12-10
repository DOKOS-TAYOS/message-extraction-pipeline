"""Synthetic-only qualification of Cohere Nano through an in-memory CPU binding."""

import argparse
import hashlib
import time
from pathlib import Path

import numpy as np

from app.audio_agreement import agreement_tokens
from app.audio_worker import SHORT_NOTE_PADDING, decode_ogg

MODEL_BYTES = 504_498_240
MODEL_SHA256 = "190d17c4cc5eb57cea55d4b8dae41ec1c033c6f7e8a7bd1efcd526d0cc4e9037"
FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/synthetic-voice.ogg"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    args = parser.parse_args()
    model = args.model.resolve(strict=True)
    if not model.is_file() or model.stat().st_size != MODEL_BYTES:
        raise ValueError("Unexpected Cohere model size")
    with model.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != MODEL_SHA256:
            raise ValueError("Unexpected Cohere model checksum")

    import crispasr

    if crispasr.__version__ != "0.8.57":
        raise RuntimeError("Unexpected CrispASR version")
    audio = decode_ogg(FIXTURE.read_bytes())
    started = time.monotonic()
    session = crispasr.Session(
        str(model), n_threads=4, backend="cohere_v2", use_gpu=False
    )
    try:
        # Diagnose fixed raw and silence-padded inputs independently. Only
        # this public synthetic fixture may be printed; never log live audio.
        expected = agreement_tokens("Dos cajas de leche")
        results = {}
        for profile, waveform in (
            ("raw", audio),
            ("padded", np.pad(audio, (SHORT_NOTE_PADDING, SHORT_NOTE_PADDING))),
        ):
            parts = session.transcribe(waveform, sample_rate=16000, language="es")
            text = " ".join(segment.text.strip() for segment in parts).strip()
            try:
                results[profile] = agreement_tokens(text) == expected
            except ValueError:
                results[profile] = False
            print(f"Synthetic {profile}: {ascii(text)}; exact={results[profile]}")
    finally:
        session.close()
    # Do not silently select the best output or relax the original gate.
    if not results["raw"]:
        raise ValueError("Synthetic Cohere quantity/unit/product check failed")
    elapsed = time.monotonic() - started
    print(f"Cohere in-memory synthetic smoke passed in {elapsed:.2f}s")


if __name__ == "__main__":
    main()
