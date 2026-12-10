"""Research-only CPU comparison of pinned ONNX candidates on a local corpus."""

import argparse
import hashlib
import json
import os
import time
from pathlib import Path

import numpy as np
import sherpa_onnx

from app.audio_worker import decode_ogg, parakeet_chunks
from scripts.evaluate_audio_corpus import audio_path, distance, load_corpus, tokens

CANDIDATES = {
    "qwen3-asr-06b": (
        "csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25",
        "68818b2313fe77bd06f6a7c5068ff3ef59d02b8a",
        ["conv_frontend.onnx", "encoder.int8.onnx", "decoder.int8.onnx", "tokenizer/*"],
    ),
    "fastconformer-es": (
        "krut42/voice-fastconformer-es-ctc-int8",
        "d7694ab533e189621361a30deb701f189abc7568",
        ["model.int8.onnx", "tokens.txt"],
    ),
}
CTC_HASHES = {
    "model.int8.onnx": "592d3342057253a342aa19cec9937f46645d35d30f52ac427a4ddc72c395a769",
    "tokens.txt": "556118db7946e6636018ef59c9e0537b05660b0398e995d60825081e77625e6a",
}


def prepare(runtime: Path) -> None:
    from huggingface_hub import snapshot_download

    for name, (repo, revision, patterns) in CANDIDATES.items():
        directory = runtime / "research-models" / name
        snapshot_download(
            repo_id=repo,
            revision=revision,
            local_dir=directory,
            allow_patterns=[*patterns, "README.md", "LICENSE", "NOTICE"],
            token=False,
            endpoint="https://huggingface.co",
        )
        if name == "fastconformer-es":
            for filename, expected in CTC_HASHES.items():
                with (directory / filename).open("rb") as file:
                    if hashlib.file_digest(file, "sha256").hexdigest() != expected:
                        raise ValueError(f"Unexpected CTC asset digest: {filename}")


def recognizer(runtime: Path, name: str) -> sherpa_onnx.OfflineRecognizer:
    threads = min(4, os.cpu_count() or 2)
    if name == "parakeet-v3":
        root = runtime / "model"
        return sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(root / "encoder.int8.onnx"),
            decoder=str(root / "decoder.int8.onnx"),
            joiner=str(root / "joiner.int8.onnx"),
            tokens=str(root / "tokens.txt"),
            model_type="nemo_transducer",
            num_threads=threads,
            provider="cpu",
        )
    root = runtime / "research-models" / name
    if name == "qwen3-asr-06b":
        return sherpa_onnx.OfflineRecognizer.from_qwen3_asr(
            conv_frontend=str(root / "conv_frontend.onnx"),
            encoder=str(root / "encoder.int8.onnx"),
            decoder=str(root / "decoder.int8.onnx"),
            tokenizer=str(root / "tokenizer"),
            num_threads=threads,
            provider="cpu",
        )
    return sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
        model=str(root / "model.int8.onnx"),
        tokens=str(root / "tokens.txt"),
        num_threads=threads,
        provider="cpu",
    )


def noisy(audio: np.ndarray, seed: int) -> np.ndarray:
    """Fixed 10 dB whole-waveform SNR, with no second lossy codec pass."""
    noise = np.random.default_rng(seed).standard_normal(len(audio)).astype(np.float32)
    signal_energy = float(np.mean(audio.astype(np.float64) ** 2))
    noise_energy = float(np.mean(noise.astype(np.float64) ** 2))
    mixed = audio + noise * np.sqrt(signal_energy / (10 * noise_energy))
    mixed *= min(1.0, 0.95 / max(float(np.max(np.abs(mixed))), 1e-8))
    return mixed.astype(np.float32)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--model", choices=["parakeet-v3", *CANDIDATES])
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    runtime = args.runtime.resolve(strict=True)
    if args.prepare:
        prepare(runtime)
        return
    if args.manifest is None or args.model is None:
        parser.error("Provide --manifest and --model for evaluation.")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    manifest = args.manifest.resolve(strict=True)
    records = load_corpus(manifest, ["original"])
    start = time.monotonic()
    model = recognizer(runtime, args.model)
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
                chunks = parakeet_chunks(audio)
                parts = []
                for chunk in chunks:
                    stream = model.create_stream()
                    stream.accept_waveform(16000, chunk)
                    model.decode_stream(stream)
                    part = stream.result.text.strip()
                    if not part:
                        raise ValueError("Empty segment")
                    parts.append(part)
                text = " ".join(parts)
            except ValueError:
                status = "rejected"
            ref = tokens(record["reference"])
            edits = distance(ref, tokens(text))
            print(
                json.dumps(
                    {
                        "model": args.model,
                        "id": record["id"],
                        "condition": condition,
                        "status": status,
                        "transcript": text,
                        "reference_words": len(ref),
                        "edits_failed_as_empty": edits,
                        "wer_lexical": round(edits / len(ref), 4),
                        "seconds_loaded": round(time.monotonic() - start, 3),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )


if __name__ == "__main__":
    main()
