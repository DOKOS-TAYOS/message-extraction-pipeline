"""Compare alternative Whisper segmentation on one authorized local corpus note."""

import argparse
import json
import os
import time
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

from app.audio_worker import decode_ogg, parakeet_chunks, prepare_waveform
from scripts.evaluate_audio_corpus import (
    audio_path,
    distance,
    installed_models,
    load_corpus,
    tokens,
)


def transcribe(model: WhisperModel, audio: np.ndarray, use_vad: bool) -> str:
    segments, _ = model.transcribe(
        audio,
        language="es",
        task="transcribe",
        beam_size=5,
        vad_filter=use_vad,
        condition_on_previous_text=False,
    )
    return "".join(segment.text for segment in segments).strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--id", required=True)
    args = parser.parse_args()
    manifest = args.manifest.resolve(strict=True)
    records = load_corpus(manifest, ["original"])
    record = next((rec for rec in records if rec["id"] == args.id), None)
    if record is None:
        parser.error("Unknown recording ID.")
    audio = decode_ogg(
        audio_path(manifest.parent, record["variants"]["original"]).read_bytes()
    )
    if len(audio) <= 20 * 16_000:
        parser.error("Choose a recording longer than 20 seconds.")
    # Same conservative speech gate and pause-based cuts as Parakeet;
    # neither the full-waveform variant nor the chunks discard speech samples.
    chunks = parakeet_chunks(audio)
    baseline, use_vad = prepare_waveform(audio)
    variants = [
        ("baseline", [baseline], use_vad),
        ("whole_no_vad", [audio], False),
        ("pause_chunks_no_vad", chunks, False),
    ]
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    ref = tokens(record["reference"])
    for name, engine, directory in installed_models(args.runtime.resolve(strict=True)):
        if engine != "whisper":
            continue
        model = WhisperModel(
            str(directory),
            device="cpu",
            compute_type="int8",
            cpu_threads=min(4, os.cpu_count() or 2),
            num_workers=1,
            local_files_only=True,
        )
        for variant, waves, vad in variants:
            start = time.monotonic()
            parts = [transcribe(model, wave, vad) for wave in waves]
            text = " ".join(part for part in parts if part)
            edits = distance(ref, tokens(text))
            print(
                json.dumps(
                    {
                        "id": record["id"],
                        "model": name,
                        "variant": variant,
                        "chunks": len(waves),
                        "empty_chunks": sum(not part for part in parts),
                        "chunk_seconds": [
                            round(len(wave) / 16000, 3) for wave in waves
                        ],
                        "transcript": text,
                        "wer_lexical": round(edits / len(ref), 4),
                        "elapsed_loaded_seconds": round(time.monotonic() - start, 3),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
        del model


if __name__ == "__main__":
    main()
