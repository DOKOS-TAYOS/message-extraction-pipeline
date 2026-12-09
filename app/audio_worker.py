"""Standalone optional transcriber; run with a separate Python environment."""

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


def main() -> None:
    model_dir = Path(sys.argv[1])
    language = sys.argv[2]
    if not model_dir.is_absolute() or not all(
        (model_dir / name).is_file()
        for name in ("config.json", "model.bin", "tokenizer.json")
    ):
        raise ValueError("A complete local model is required")
    if language not in {"es", "en", "auto"}:
        raise ValueError("Unsupported transcription language")
    audio, use_vad = prepare_waveform(
        decode_ogg(sys.stdin.buffer.read(MAX_BYTES + 1))
    )
    model = WhisperModel(
        str(model_dir),
        device="cpu",
        compute_type="int8",
        cpu_threads=min(4, os.cpu_count() or 2),
        num_workers=1,
        local_files_only=True,
    )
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
    text = "".join(parts).strip()
    if not text:
        raise ValueError("No speech transcribed")
    sys.stdout.write(json.dumps(text, ensure_ascii=True))


if __name__ == "__main__":
    main()
