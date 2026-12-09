"""Synthetic-only CPU model comparison; never used by the production worker."""

import argparse
import json
import os
import re
import subprocess
import time
import unicodedata
from pathlib import Path

import psutil

from app.audio_worker import decode_ogg, prepare_waveform

THREADS = min(4, os.cpu_count() or 2)
PARAKEET = "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
PARAKEET_REV = "876ff91b4ab4b89c328afdb2b27ff879d3e42f87"
BASE_REV = "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"
ROOT = Path(__file__).resolve().parents[1]
FIXTURES = (
    ("order", "Dos cajas de leche", ("dos", "cajas", "leche")),
    (
        "correction",
        "No son cinco kilos de patatas, son tres",
        ("no", "cinco", "kilos", "patatas", "tres"),
    ),
    (
        "hours",
        "Registra cuarenta y cinco minutos de reunión y una hora de desarrollo",
        ("cuarenta", "cinco", "minutos", "reunion", "una", "hora", "desarrollo"),
    ),
)


def download(root: Path) -> None:
    from huggingface_hub import snapshot_download

    for repo, revision, folder, patterns in (
        (
            "Systran/faster-whisper-base",
            BASE_REV,
            "whisper-base",
            ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"],
        ),
        (
            PARAKEET,
            PARAKEET_REV,
            "parakeet",
            ["encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"],
        ),
    ):
        snapshot_download(
            repo_id=repo,
            revision=revision,
            local_dir=root / folder,
            allow_patterns=patterns,
            token=False,
            endpoint="https://huggingface.co",
        )


def words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    for number, spoken in (
        ("45", "cuarenta y cinco"),
        ("2", "dos"),
        ("3", "tres"),
        ("5", "cinco"),
        ("1", "una"),
    ):
        text = re.sub(r"\b" + number + r"\b", spoken, text)
    return re.findall(r"\w+", text)


def edit_distance(a: list[str], b: list[str]) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        next_row = [i]
        for j, y in enumerate(b, 1):
            next_row.append(min(row[j] + 1, next_row[-1] + 1, row[j - 1] + (x != y)))
        row = next_row
    return row[-1]


def generate(directory: Path) -> None:
    """Additional test sentences, generated offline on Linux CI."""
    directory.mkdir(exist_ok=False)
    for name, reference, _ in FIXTURES[1:]:
        wav = directory / (name + ".wav")
        ogg = directory / (name + ".ogg")
        subprocess.run(
            ["espeak-ng", "-v", "es", "-s", "145", "-w", str(wav), reference],
            check=True,
        )
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(wav),
                "-ac",
                "1",
                "-ar",
                "48000",
                "-c:a",
                "libopus",
                "-b:a",
                "24k",
                str(ogg),
            ],
            check=True,
        )
        wav.unlink()


def load_backend(backend: str, root: Path):
    if backend == "parakeet":
        import sherpa_onnx

        model = root / "parakeet"
        recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(model / "encoder.int8.onnx"),
            decoder=str(model / "decoder.int8.onnx"),
            joiner=str(model / "joiner.int8.onnx"),
            tokens=str(model / "tokens.txt"),
            model_type="nemo_transducer",
            num_threads=THREADS,
            provider="cpu",
        )

        def recognize(audio, use_vad):
            stream = recognizer.create_stream()
            stream.accept_waveform(16000, audio)
            recognizer.decode_stream(stream)
            return stream.result.text

        return recognize

    from faster_whisper import WhisperModel

    model = WhisperModel(
        str(root / backend),
        device="cpu",
        compute_type="int8",
        cpu_threads=THREADS,
        num_workers=1,
        local_files_only=True,
    )

    def recognize(audio, use_vad):
        segments, _ = model.transcribe(
            audio,
            language="es",
            task="transcribe",
            beam_size=5,
            vad_filter=use_vad,
            condition_on_previous_text=False,
        )
        return "".join(segment.text for segment in segments)

    return recognize


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", required=True, type=Path)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--backend", choices=["whisper-base", "model", "parakeet"])
    parser.add_argument("--generate", type=Path)
    parser.add_argument("--fixtures", type=Path)
    args = parser.parse_args()
    root = args.models.resolve(strict=True)
    if args.prepare:
        download(root)
        return
    if args.generate:
        generate(args.generate)
        return
    if not args.backend:
        parser.error("Choose --backend, --prepare or --generate.")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    process = psutil.Process()
    started = time.monotonic()
    recognize = load_backend(args.backend, root)
    print(
        json.dumps(
            {
                "backend": args.backend,
                "load_seconds": round(time.monotonic() - started, 3),
                "rss_after_load_mib": round(process.memory_info().rss / 2**20, 1),
                "threads": THREADS,
            }
        ),
        flush=True,
    )
    for name, reference, critical in FIXTURES:
        if name == "order":
            file = ROOT / "tests" / "fixtures" / "synthetic-voice.ogg"
        elif args.fixtures:
            file = args.fixtures / (name + ".ogg")
        else:
            continue
        waveform = decode_ogg(file.read_bytes())
        if len(waveform) > 20 * 16000:
            raise ValueError("Benchmark fixtures must be short")
        audio, use_vad = prepare_waveform(waveform)
        started = time.monotonic()
        text = recognize(audio, use_vad).strip()
        elapsed = time.monotonic() - started
        tokens = words(text)
        ref = words(reference)
        print(
            json.dumps(
                {
                    "backend": args.backend,
                    "fixture": name,
                    "transcript": text,
                    "reference": reference,
                    "wer": round(edit_distance(ref, tokens) / len(ref), 4),
                    "missing_critical_words": [w for w in critical if w not in tokens],
                    "inference_seconds": round(elapsed, 3),
                    "rtf": round(elapsed / (len(waveform) / 16000), 3),
                    "rss_after_inference_mib": round(process.memory_info().rss / 2**20, 1),
                },
                ensure_ascii=True,
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
