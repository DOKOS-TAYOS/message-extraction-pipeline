"""Final research comparison of local GGUF ASR engines on the public corpus."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

from app.audio_worker import decode_ogg, load_transcriber
from scripts.audio_candidate_comparison import noisy
from scripts.audio_model_agreement import agreement_tokens
from scripts.evaluate_audio_corpus import audio_path, distance, load_corpus, tokens

MODELS = {
    "transcribepsy": (
        "qvac/TranscribePsy-250M-EU-sub-gguf",
        "transcribepsy-250m-eu-sub.gguf",
    ),
    "cohere-nano": (
        "cstr/cohere-transcribe-2.0-nano-GGUF",
        "cohere-transcribe-2-nano-q8_0.gguf",
    ),
    "canary-gguf": (
        "handy-computer/canary-180m-flash-gguf",
        "canary-180m-flash-Q8_0.gguf",
    ),
}
MAX_BYTES = 2_500_000_000
PINNED_REVISIONS = {
    "cohere-nano": "e6ea048e799a67d0d41085ccb48d72f34a6aaecb",
    "canary-gguf": "8b01fc77ac169a0a05c5c0332bbfe54acf65c26f",
    "transcribepsy": "7e614f52019c71241714a9202b15508d46c176d9",
}


def prepare(name: str, root: Path) -> None:
    from huggingface_hub import HfApi, hf_hub_download

    repo, filename = MODELS[name]
    info = HfApi(endpoint="https://huggingface.co", token=False).model_info(
        repo, revision=PINNED_REVISIONS[name], files_metadata=True
    )
    asset = next(item for item in info.siblings if item.rfilename == filename)
    if asset.size is None or not 0 < asset.size <= MAX_BYTES:
        raise ValueError("Missing or oversized model asset")
    # The first experiment resolved these revisions; repeat them exactly.
    root.mkdir(parents=True, exist_ok=False)
    path = Path(
        hf_hub_download(
            repo_id=repo,
            filename=filename,
            revision=info.sha,
            local_dir=root,
            token=False,
            endpoint="https://huggingface.co",
        )
    )
    if path.stat().st_size != asset.size:
        raise ValueError("Downloaded size differs from metadata")
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if asset.lfs and digest != asset.lfs.sha256:
        raise ValueError("Downloaded digest differs from Hub LFS metadata")
    print(
        json.dumps(
            {
                "model": name,
                "revision": info.sha,
                "asset_bytes": asset.size,
                "sha256": digest,
            }
        ),
        flush=True,
    )


def write_wav(path: Path, audio: np.ndarray) -> None:
    pcm = np.rint(np.clip(audio, -1.0, 32767 / 32768) * 32768).astype("<i2")
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(16000)
        file.writeframes(pcm.tobytes())


def external(
    name: str, binary: Path, model: Path, audio: np.ndarray
) -> tuple[str, int, float]:
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        wav = root / "note.wav"
        write_wav(wav, audio)
        if name == "transcribepsy":
            command = [
                str(binary),
                "--model",
                str(model),
                "--wav",
                str(wav),
                "--threads",
                "4",
                "--backend",
                "cpu",
            ]
        else:
            command = [
                str(binary),
                "-m",
                str(model),
                "-f",
                str(wav),
                "-l",
                "es",
                "-t",
                "4",
                "--no-gpu",
                "-otxt",
                "-of",
                str(root / "transcript"),
                "--no-timestamps",
            ]
            if name == "cohere-nano":
                command += ["--transcript-mode", "verbatim"]
        timing = root / "rss.txt"
        start = time.monotonic()
        result = subprocess.run(
            ["/usr/bin/time", "-f", "%M", "-o", str(timing), *command],
            cwd=binary.parent,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        elapsed = time.monotonic() - start
        if result.returncode:
            print(result.stderr[-4000:], file=sys.stderr)
            raise RuntimeError(f"Native engine exited {result.returncode}")
        text = (
            result.stdout.strip()
            if name == "transcribepsy"
            else (root / "transcript.txt").read_text(encoding="utf-8").strip()
        )
        return text, int(timing.read_text().strip()), elapsed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--model", choices=["parakeet-v3", *MODELS], required=True)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    runtime = args.runtime.resolve(strict=True)
    root = runtime / "research-models" / args.model
    if args.prepare:
        prepare(args.model, root)
        return
    if args.manifest is None:
        parser.error("Provide --manifest")
    manifest = args.manifest.resolve(strict=True)
    records = load_corpus(manifest, ["original"])
    if args.model == "parakeet-v3":
        recognize = load_transcriber(runtime / "model", "parakeet", "es")
    else:
        if args.binary is None:
            parser.error("Provide --binary")
        binary = args.binary.resolve(strict=True)
        model = (root / MODELS[args.model][1]).resolve(strict=True)
    for index, record in enumerate(records):
        waveform = decode_ogg(
            audio_path(manifest.parent, record["variants"]["original"]).read_bytes()
        )
        for condition, audio in (
            ("clean", waveform),
            ("white_10dB", noisy(waveform, 20261210 + index)),
        ):
            rss = None
            if args.model == "parakeet-v3":
                start = time.monotonic()
                text = recognize(audio).strip()
                elapsed = time.monotonic() - start
            else:
                text, rss, elapsed = external(args.model, binary, model, audio)
            reference = tokens(record["reference"])
            norm = agreement_tokens(record["reference"])
            hypothesis = agreement_tokens(text) if text else []
            print(
                json.dumps(
                    {
                        "model": args.model,
                        "id": record["id"],
                        "condition": condition,
                        "transcript": text,
                        "status": "ok" if text else "empty",
                        "lexical_edits": distance(reference, tokens(text)),
                        "reference_words": len(reference),
                        "normalized_edits": distance(norm, hypothesis),
                        "normalized_words": len(norm),
                        "seconds": round(elapsed, 3),
                        "timing": "loaded" if rss is None else "cold-native-process",
                        "peak_native_rss_kib": rss,
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )


if __name__ == "__main__":
    main()
