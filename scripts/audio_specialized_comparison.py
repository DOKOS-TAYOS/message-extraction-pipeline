"""Evaluate additional pinned Spanish ASR candidates, locally on CPU."""

import argparse
import json
import os
import time
from pathlib import Path

import numpy as np
import sherpa_onnx

from app.audio_worker import decode_ogg, load_transcriber, parakeet_chunks
from scripts.audio_candidate_comparison import noisy
from scripts.audio_model_agreement import agreement_tokens
from scripts.evaluate_audio_corpus import audio_path, distance, load_corpus, tokens

WHISPER_FILES = (
    "config.json",
    "model.bin",
    "tokenizer.json",
    "vocabulary.json",
    "preprocessor_config.json",
)
CANDIDATES = {
    "canary-180m": (
        "csukuangfj/sherpa-onnx-nemo-canary-180m-flash-en-es-de-fr-int8",
        "b3fd7d9883a92f767be20b3792b9d54883a2f18f",
        ("encoder.int8.onnx", "decoder.int8.onnx", "tokens.txt"),
    ),
    "omni-1b-v2": (
        "csukuangfj2/sherpa-onnx-omnilingual-asr-1600-languages-1B-ctc-v2-int8-2026-02-05",
        "5243e02858d1428b8fbeeb5f7f1cc6fccf4d9433",
        ("model.int8.onnx", "tokens.txt"),
    ),
    "whisper-turbo-es": (
        "nunu-willump/whisper-large-v3-turbo-es-ct2",
        "a941c12bf808bf9e98b3d115f53dd33bd2b4e18b",
        WHISPER_FILES,
    ),
    "whisper-turbo-latam": (
        "nekusu/faster-whisper-large-v3-turbo-latam-int8-ct2",
        "cdc3c64a38e8278e84efe9ea9342a9e15466837c",
        WHISPER_FILES,
    ),
}
MAX_BYTES = 2_500_000_000


def prepare(name: str, root: Path) -> None:
    from huggingface_hub import HfApi, snapshot_download

    repo, revision, required = CANDIDATES[name]
    api = HfApi(endpoint="https://huggingface.co", token=False)
    info = api.model_info(repo, revision=revision, files_metadata=True)
    names = set(required) | {
        "README.md",
        "LICENSE",
        "LICENSE-Whisper",
        "UPSTREAM_MODEL_CARD.md",
        "conversion.json",
    }
    assets = {
        item.rfilename: item.size
        for item in info.siblings
        if item.rfilename in names
    }
    if (
        not set(required) <= assets.keys()
        or any(size is None for size in assets.values())
        or sum(assets.values()) > MAX_BYTES
    ):
        raise ValueError("Missing or oversized pinned model assets")
    root.mkdir(parents=True, exist_ok=False)
    snapshot_download(
        repo_id=repo,
        revision=revision,
        local_dir=root,
        allow_patterns=list(assets),
        token=False,
        endpoint="https://huggingface.co",
    )
    for filename, size in assets.items():
        if (root / filename).stat().st_size != size:
            raise ValueError("Downloaded asset size differs from metadata")
    print(
        json.dumps({"model": name, "asset_bytes": sum(assets.values())}),
        flush=True,
    )


def load_candidate(name: str, runtime: Path):
    if name == "parakeet-v3":
        return load_transcriber(runtime / "model", "parakeet", "es")
    root = runtime / "research-models" / name
    if name.startswith("whisper-"):
        return load_transcriber(root, "whisper", "es")
    threads = min(4, os.cpu_count() or 2)
    if name == "canary-180m":
        model = sherpa_onnx.OfflineRecognizer.from_nemo_canary(
            encoder=str(root / "encoder.int8.onnx"),
            decoder=str(root / "decoder.int8.onnx"),
            tokens=str(root / "tokens.txt"),
            src_lang="es",
            tgt_lang="es",
            num_threads=threads,
            provider="cpu",
        )
    else:
        model = sherpa_onnx.OfflineRecognizer.from_omnilingual_asr_ctc(
            model=str(root / "model.int8.onnx"),
            tokens=str(root / "tokens.txt"),
            num_threads=threads,
            provider="cpu",
        )

    def recognize(audio: np.ndarray) -> str:
        parts = []
        for chunk in parakeet_chunks(audio):
            stream = model.create_stream()
            stream.accept_waveform(16000, chunk)
            model.decode_stream(stream)
            part = stream.result.text.strip()
            if not part:
                raise ValueError("Empty segment")
            parts.append(part)
        return " ".join(parts)

    return recognize


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--model", choices=["parakeet-v3", *CANDIDATES], required=True)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    runtime = args.runtime.resolve(strict=True)
    if args.prepare:
        if args.model not in CANDIDATES:
            parser.error("Parakeet comes from the existing runtime.")
        prepare(args.model, runtime / "research-models" / args.model)
        return
    if args.manifest is None:
        parser.error("Provide --manifest for inference.")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    manifest = args.manifest.resolve(strict=True)
    records = load_corpus(manifest, ["original"])
    start = time.monotonic()
    recognize = load_candidate(args.model, runtime)
    print(
        json.dumps(
            {"model": args.model, "load_seconds": round(time.monotonic() - start, 3)}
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
            text = ""
            status = "ok"
            try:
                text = recognize(audio).strip()
                if not text:
                    status = "empty"
            except ValueError:
                status = "rejected"
            elapsed = time.monotonic() - start
            reference = tokens(record["reference"])
            edits = distance(reference, tokens(text))
            normalized_ref = agreement_tokens(record["reference"])
            try:
                normalized_hypothesis = agreement_tokens(text) if text else []
                normalized_edits = distance(normalized_ref, normalized_hypothesis)
            except ValueError:
                normalized_edits = None
            print(
                json.dumps(
                    {
                        "model": args.model,
                        "id": record["id"],
                        "condition": condition,
                        "status": status,
                        "transcript": text,
                        "reference_words": len(reference),
                        "edits_failed_as_empty": edits,
                        "wer_lexical": round(edits / len(reference), 4),
                        "normalized_words": len(normalized_ref),
                        "normalized_edits": normalized_edits,
                        "seconds_loaded": round(elapsed, 3),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )


if __name__ == "__main__":
    main()
