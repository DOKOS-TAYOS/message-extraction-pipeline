"""Prepare paired local speech-enhancement experiments; never used in production."""

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

from scripts.evaluate_audio_corpus import load_corpus

RATE = 48_000
FFT_DELAY = 1200


def ffmpeg(args: list[str], data: bytes | None = None) -> bytes:
    return subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-threads",
            "1",
            "-filter_threads",
            "1",
            *args,
        ],
        input=data,
        capture_output=True,
        check=True,
        timeout=120,
    ).stdout


def decode(path: Path) -> np.ndarray:
    data = ffmpeg(
        [
            "-i",
            str(path),
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "-t",
            "121",
            "-f",
            "f32le",
            "pipe:1",
        ]
    )
    audio = np.frombuffer(data, dtype="<f4").copy()
    if not 0 < len(audio) < 121 * RATE or not np.isfinite(audio).all():
        raise ValueError("Invalid bounded experiment waveform")
    return audio


def encode(path: Path, audio: np.ndarray, codec: list[str]) -> None:
    ffmpeg(
        [
            "-f",
            "f32le",
            "-ar",
            str(RATE),
            "-ac",
            "1",
            "-i",
            "pipe:0",
            *codec,
            str(path),
        ],
        audio.astype("<f4").tobytes(),
    )


def file_entry(path: Path) -> dict:
    return {
        "path": path.name,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def write_ogg(path: Path, audio: np.ndarray) -> dict:
    encode(path, audio, ["-c:a", "libopus", "-b:a", "24k"])
    return file_entry(path)


def sdr(reference: np.ndarray, signal: np.ndarray) -> float:
    ref = reference.astype(np.float64)
    error = signal.astype(np.float64) - ref
    return float(
        10 * np.log10((np.dot(ref, ref) + 1e-20) / (np.dot(error, error) + 1e-20))
    )


def noisy_pair(
    reference: np.ndarray, snr: int, seed: int
) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    noise = rng.normal(0, 1, len(reference)).astype(np.float32)
    energy = np.linalg.norm(reference)
    if energy <= 1e-8:
        raise ValueError("Silent reference")
    noise *= energy / (np.linalg.norm(noise) * 10 ** (snr / 20))
    mixed = reference + noise
    gain = min(1.0, 0.9 / max(float(np.max(np.abs(mixed))), 1e-8))
    return reference * gain, mixed * gain


def align_length(audio: np.ndarray, samples: int) -> np.ndarray:
    # Delay compensation must happen in the external tool. Only tolerate a
    # small tail-length difference from block framing; never time-shift words.
    if abs(len(audio) - samples) > RATE // 5:
        raise ValueError("Enhancer changed duration by more than 200 ms")
    return np.pad(audio[:samples], (0, max(0, samples - len(audio))))


def fft_filter(wav: Path, out: Path) -> None:
    # At 48 kHz afftdn has a measured 25 ms delay. Flush the tail before
    # removing those samples; a shifted signal invalidates the SDR.
    ffmpeg(
        [
            "-i",
            str(wav),
            "-af",
            f"apad=pad_len={FFT_DELAY},afftdn=nr=12:nf=-45:tn=1,"
            f"atrim=start_sample={FFT_DELAY}",
            str(out),
        ]
    )


def prepare(
    manifest: Path, out: Path, deep_filter: Path | None, snrs: list[int]
) -> None:
    manifest = manifest.resolve(strict=True)
    records = load_corpus(manifest, ["original"])
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    output = []
    metrics = []
    for index, record in enumerate(records):
        name = record["id"]
        original = (manifest.parent / record["variants"]["original"]["path"]).resolve(
            strict=True
        )
        reference = decode(original)
        if len(reference) > 120 * RATE:
            raise ValueError("Reference exceeds two minutes")
        copied = out / (name + "_original.ogg")
        shutil.copyfile(original, copied)
        variants = {"original": file_entry(copied)}
        for snr in snrs:
            clean, mixed = noisy_pair(reference, snr, 20261210 + index)
            condition = f"white_{snr}dB"
            with tempfile.TemporaryDirectory(prefix="mep-enhance-", dir=out) as folder:
                root = Path(folder)
                wav = root / "input.wav"
                encode(wav, mixed, ["-c:a", "pcm_s16le"])
                baseline = align_length(decode(wav), len(clean))
                variants[condition] = write_ogg(
                    out / f"{name}_{condition}.ogg", baseline
                )
                fft = root / "fft.wav"
                started = time.monotonic()
                fft_filter(wav, fft)
                elapsed = time.monotonic() - started
                enhanced = align_length(decode(fft), len(clean))
                variants[condition + "_fft"] = write_ogg(
                    out / f"{name}_{condition}_fft.ogg", enhanced
                )
                metrics.append(
                    {
                        "id": name,
                        "condition": condition,
                        "enhancer": "afftdn",
                        "sdr_gain_db": round(
                            sdr(clean, enhanced) - sdr(clean, baseline), 3
                        ),
                        "seconds": round(elapsed, 3),
                    }
                )
                if deep_filter is not None:
                    # The CLI's -D removes delay from the start; append a
                    # short tail to flush the network and preserve speech.
                    neural_wav = root / "neural.wav"
                    encode(
                        neural_wav,
                        np.pad(mixed, (0, RATE // 10)),
                        ["-c:a", "pcm_s16le"],
                    )
                    dest = root / "deep"
                    dest.mkdir()
                    started = time.monotonic()
                    subprocess.run(
                        [
                            str(deep_filter),
                            "-D",
                            "-v",
                            "-o",
                            str(dest),
                            str(neural_wav),
                        ],
                        check=True,
                        timeout=120,
                    )
                    elapsed = time.monotonic() - started
                    results = list(dest.glob("*.wav"))
                    if len(results) != 1:
                        raise ValueError("Expected exactly one enhanced WAV")
                    enhanced = align_length(decode(results[0]), len(clean))
                    variants[condition + "_deepfilter"] = write_ogg(
                        out / f"{name}_{condition}_deepfilter.ogg", enhanced
                    )
                    metrics.append(
                        {
                            "id": name,
                            "condition": condition,
                            "enhancer": "deep-filter",
                            "sdr_gain_db": round(
                                sdr(clean, enhanced) - sdr(clean, baseline), 3
                            ),
                            "seconds": round(elapsed, 3),
                        }
                    )
        output.append(
            {
                "id": name,
                "duration_seconds": record["duration_seconds"],
                "reference": record["reference"],
                "expected_records": record.get("expected_records", []),
                "variants": variants,
            }
        )
    (out / "manifest.json").write_text(
        json.dumps({"recordings": output}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out / "acoustics.json").write_text(
        json.dumps(metrics, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"Prepared {len(output)} recordings and {len(metrics)} enhancement measurements."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--deep-filter",
        type=Path,
        help="Trusted local deep-filter executable; optional",
    )
    parser.add_argument("--snr", type=int, choices=[0, 10], action="append")
    args = parser.parse_args()
    prepare(
        args.manifest,
        args.out,
        args.deep_filter.resolve(strict=True) if args.deep_filter else None,
        list(dict.fromkeys(args.snr or [10, 0])),
    )


if __name__ == "__main__":
    main()
