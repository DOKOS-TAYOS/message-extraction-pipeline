"""Standalone optional transcriber; run with a separate Python environment."""

import argparse
import io
import json
import os
import sys
from pathlib import Path

import av
import numpy as np
from faster_whisper import WhisperModel
from faster_whisper.vad import get_speech_timestamps

MAX_BYTES = 4 * 1024 * 1024
MAX_SAMPLES = 120 * 16_000
SHORT_NOTE_SAMPLES = 5 * 16_000
SHORT_NOTE_PADDING = 6400
PARAKEET_MAX_SAMPLES = 20 * 16_000


def decode_ogg(data: bytes) -> np.ndarray:
    if not data.startswith(b"OggS") or len(data) > MAX_BYTES:
        raise ValueError("Invalid Ogg input")
    chunks: list[np.ndarray] = []
    samples = 0

    def collect(frames: list[av.AudioFrame]) -> None:
        nonlocal samples
        for frame in frames:
            samples += frame.samples
            if samples > MAX_SAMPLES:
                raise ValueError("Audio duration exceeds two minutes")
            chunks.append(frame.to_ndarray().reshape(-1))

    # Force the Ogg demuxer on an in-memory stream: never interpret paths or URLs.
    with av.open(io.BytesIO(data), mode="r", format="ogg") as container:
        if (
            len(container.streams) != 1
            or len(container.streams.audio) != 1
            or container.streams.audio[0].codec_context.name != "opus"
        ):
            raise ValueError("Only a single Ogg/Opus audio stream is supported")
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=16_000)
        for frame in container.decode(audio=0):
            collect(resampler.resample(frame))
        collect(resampler.resample(None))
    if not chunks or samples == 0:
        raise ValueError("Empty audio")
    return np.concatenate(chunks).astype(np.float32, copy=False)


def prepare_waveform(audio: np.ndarray) -> tuple[np.ndarray, bool]:
    """Preserve boundary phonemes in short notes while rejecting absent speech."""
    if len(audio) > SHORT_NOTE_SAMPLES:
        return audio, True
    if not get_speech_timestamps(audio):
        raise ValueError("No speech detected")
    # Keep the original samples intact. VAD is a gate, not a crop, for short
    # notes; symmetric silence improved quantity recognition on both CI OSes.
    return np.pad(audio, (SHORT_NOTE_PADDING, SHORT_NOTE_PADDING)), False


def segment_bounds(samples: int, speech: list[dict]) -> list[tuple[int, int]]:
    """Partition a long note at natural silences, without dropping any samples."""
    if not speech:
        raise ValueError("No speech detected")
    if samples <= PARAKEET_MAX_SAMPLES:
        return [(0, samples)]
    cuts = [
        (left["end"] + right["start"]) // 2
        for left, right in zip(speech, speech[1:])
        if right["start"] - left["end"] >= 1600
    ]
    cuts.append(samples)
    bounds = []
    start = 0
    while start < samples:
        end = max(
            (cut for cut in cuts if start < cut <= start + PARAKEET_MAX_SAMPLES),
            default=start,
        )
        if end == start:
            raise ValueError("Long continuous audio: send shorter notes with pauses")
        bounds.append((start, end))
        start = end
    return bounds


def parakeet_chunks(audio: np.ndarray) -> list[np.ndarray]:
    speech = get_speech_timestamps(
        audio, min_silence_duration_ms=400, speech_pad_ms=100
    )
    bounds = segment_bounds(len(audio), speech)
    return [
        np.pad(audio[start:end], (SHORT_NOTE_PADDING, SHORT_NOTE_PADDING))
        if end - start <= SHORT_NOTE_SAMPLES
        else audio[start:end]
        for start, end in bounds
    ]


def load_transcriber(model_dir: Path, engine: str, language: str):
    """Return a local, reusable callable; loading is separate from recognition."""
    if engine == "parakeet":
        import sherpa_onnx

        files = (
            "encoder.int8.onnx",
            "decoder.int8.onnx",
            "joiner.int8.onnx",
            "tokens.txt",
        )
        if not model_dir.is_absolute() or not all(
            (model_dir / name).is_file() for name in files
        ):
            raise ValueError("A complete local Parakeet model is required")
        recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(model_dir / files[0]),
            decoder=str(model_dir / files[1]),
            joiner=str(model_dir / files[2]),
            tokens=str(model_dir / files[3]),
            model_type="nemo_transducer",
            num_threads=min(4, os.cpu_count() or 2),
            provider="cpu",
        )

        def recognize(audio: np.ndarray) -> str:
            parts = []
            for chunk in parakeet_chunks(audio):
                stream = recognizer.create_stream()
                stream.accept_waveform(16000, chunk)
                recognizer.decode_stream(stream)
                text = stream.result.text.strip()
                if not text:
                    raise ValueError("Unrecognized speech segment")
                parts.append(text)
            return " ".join(parts)

        # Parakeet is multilingual; unlike Whisper it has no language forcing.
        return recognize

    if engine != "whisper":
        raise ValueError("Unsupported audio engine")
    if not model_dir.is_absolute() or not all(
        (model_dir / name).is_file()
        for name in ("config.json", "model.bin", "tokenizer.json")
    ):
        raise ValueError("A complete local Whisper model is required")
    model = WhisperModel(
        str(model_dir),
        device="cpu",
        compute_type="int8",
        cpu_threads=min(4, os.cpu_count() or 2),
        num_workers=1,
        local_files_only=True,
    )

    def recognize(audio: np.ndarray) -> str:
        audio, use_vad = prepare_waveform(audio)
        segments, _ = model.transcribe(
            audio,
            language=None if language == "auto" else language,
            task="transcribe",
            beam_size=5,
            vad_filter=use_vad,
            condition_on_previous_text=False,
        )
        parts = []
        length = 0
        for segment in segments:
            length += len(segment.text)
            if length > 100_000:
                raise ValueError("Transcription too long")
            parts.append(segment.text)
        return "".join(parts)

    return recognize


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_dir", type=Path)
    parser.add_argument("language", choices=["es", "en", "auto"])
    parser.add_argument(
        "engine", choices=["whisper", "parakeet"], nargs="?", default="whisper"
    )
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    # Read and validate untrusted audio before spending resources loading weights.
    audio = None if args.check else decode_ogg(sys.stdin.buffer.read(MAX_BYTES + 1))
    recognize = load_transcriber(args.model_dir, args.engine, args.language)
    if args.check:
        return
    text = recognize(audio).strip()
    if not text or len(text) > 100_000:
        raise ValueError("No speech transcribed or transcription too long")
    sys.stdout.write(json.dumps(text, ensure_ascii=True))


if __name__ == "__main__":
    main()
