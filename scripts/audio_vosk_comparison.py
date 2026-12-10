"""Research-only Vosk Spanish CPU benchmark on the existing local corpus."""

import argparse
import hashlib
import json
import stat
import time
import zipfile
from pathlib import Path, PurePosixPath

import numpy as np

from app.audio_worker import decode_ogg
from scripts.audio_candidate_comparison import noisy
from scripts.evaluate_audio_corpus import audio_path, distance, load_corpus, tokens

MODEL_NAME = "vosk-model-small-es-0.42"
LARGE_MODEL_NAME = "vosk-model-es-0.42"


def unpack_model(archive: Path, destination: Path, *, large: bool = False) -> None:
    """Bound and validate an official versioned archive before extracting data."""
    model_name = LARGE_MODEL_NAME if large else MODEL_NAME
    compressed_limit = 2_500_000_000 if large else 100_000_000
    expanded_limit = 4_000_000_000 if large else 250_000_000
    if not 0 < archive.stat().st_size <= compressed_limit:
        raise ValueError("Unexpected Vosk archive size")
    with archive.open("rb") as file:
        print(
            "Observed archive SHA-256:", hashlib.file_digest(file, "sha256").hexdigest()
        )
    with zipfile.ZipFile(archive) as model_zip:
        entries = model_zip.infolist()
        expanded_bytes = sum(entry.file_size for entry in entries)
        if len(entries) > 500 or expanded_bytes > expanded_limit:
            raise ValueError("Unexpected expanded model size")
        names = set()
        for entry in entries:
            path = PurePosixPath(entry.filename)
            if (
                path.is_absolute()
                or not path.parts
                or path.parts[0] != model_name
                or ".." in path.parts
                or "\\" in entry.filename
                or ":" in entry.filename
                or path in names
                or stat.S_ISLNK(entry.external_attr >> 16)
            ):
                raise ValueError("Invalid archive member")
            names.add(path)
        destination.mkdir(parents=True, exist_ok=False)
        model_zip.extractall(destination)
        print(
            json.dumps(
                {
                    "archive_bytes": archive.stat().st_size,
                    "expanded_bytes": expanded_bytes,
                    "model": model_name,
                }
            ),
            flush=True,
        )


def transcribe(model, waveform: np.ndarray) -> str:
    """Use Vosk's native endpoints; retain every final and intermediate result."""
    from vosk import KaldiRecognizer

    rec = KaldiRecognizer(model, 16000)
    pcm = np.rint(np.clip(waveform, -1.0, 32767 / 32768) * 32768).astype("<i2")
    parts = []
    for offset in range(0, len(pcm), 4000):
        if rec.AcceptWaveform(pcm[offset : offset + 4000].tobytes()):
            text = json.loads(rec.Result())["text"].strip()
            if text:
                parts.append(text)
    text = json.loads(rec.FinalResult())["text"].strip()
    if text:
        parts.append(text)
    return " ".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", required=True, type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--large", action="store_true")
    args = parser.parse_args()
    if args.archive is not None:
        unpack_model(
            args.archive.resolve(strict=True),
            args.model_dir.resolve(),
            large=args.large,
        )
        return
    if args.manifest is None:
        parser.error("Provide --manifest for inference.")

    from vosk import Model, SetLogLevel

    manifest = args.manifest.resolve(strict=True)
    records = load_corpus(manifest, ["original"])
    label = "vosk-large-es" if args.large else "vosk-small-es"
    SetLogLevel(-1)
    start = time.monotonic()
    model = Model(model_path=str(args.model_dir.resolve(strict=True)))
    print(
        json.dumps(
            {
                "model": label,
                "load_seconds": round(time.monotonic() - start, 3),
            }
        ),
        flush=True,
    )
    for index, record in enumerate(records):
        waveform = decode_ogg(
            audio_path(manifest.parent, record["variants"]["original"]).read_bytes()
        )
        for condition, audio in (
            ("clean", waveform),
            ("white_10dB", noisy(waveform, 20261210 + index)),
        ):
            start = time.monotonic()
            text = transcribe(model, audio)
            elapsed = time.monotonic() - start
            ref = tokens(record["reference"])
            edits = distance(ref, tokens(text))
            print(
                json.dumps(
                    {
                        "model": label,
                        "id": record["id"],
                        "condition": condition,
                        "status": "ok" if text else "empty",
                        "transcript": text,
                        "reference_words": len(ref),
                        "edits_failed_as_empty": edits,
                        "wer_lexical": round(edits / len(ref), 4),
                        "seconds_loaded": round(elapsed, 3),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )


if __name__ == "__main__":
    main()
