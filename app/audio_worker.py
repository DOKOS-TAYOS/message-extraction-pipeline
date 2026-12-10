"""Standalone optional transcriber; run with a separate Python environment."""

import argparse
import io
import json
import os
import sys
import wave
from collections.abc import Callable
from pathlib import Path

import av
import numpy as np

MAX_BYTES = 4 * 1024 * 1024
MAX_SAMPLES = 120 * 16_000
SHORT_NOTE_SAMPLES = 5 * 16_000
SHORT_NOTE_PADDING = 6400
PARAKEET_MAX_SAMPLES = 20 * 16_000
AUDIO_PROFILES = ("raw", "standard", "denoise", "dehum")
COHERE_MODEL = "cohere-transcribe-2-nano-q8_0.gguf"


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


def encode_wav(audio: np.ndarray) -> bytes:
    """Canonical bounded 16 kHz mono PCM for an explicitly enabled API."""
    if (
        audio.ndim != 1
        or not 0 < len(audio) <= MAX_SAMPLES
        or not np.isfinite(audio).all()
    ):
        raise ValueError("Invalid decoded audio")
    pcm = np.rint(np.clip(audio, -1.0, 32767 / 32768) * 32768).astype("<i2")
    output = io.BytesIO()
    with wave.open(output, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(16_000)
        file.writeframes(pcm.tobytes())
    return output.getvalue()


def standard_waveform(audio: np.ndarray) -> np.ndarray:
    """Remove DC and apply limited gain, without changing duration or clipping."""
    if (
        audio.ndim != 1
        or not 0 < len(audio) <= MAX_SAMPLES
        or not np.isfinite(audio).all()
    ):
        raise ValueError("Invalid decoded audio")
    cleaned = audio.astype(np.float32, copy=True)
    cleaned -= float(np.mean(cleaned, dtype=np.float64))
    peak = float(np.max(np.abs(cleaned)))
    if peak > 1e-5:
        # Keep loud speech below full scale; boost weak recordings by at most 3x.
        cleaned *= min(3.0, 0.90 / peak)
    return cleaned


def spectral_denoise(audio: np.ndarray, speech: list[dict]) -> np.ndarray:
    """Conservative stationary-noise suppression using observed non-speech frames."""
    if not speech:
        raise ValueError("No speech detected")
    nfft, hop = 512, 256
    padded = np.pad(audio, (nfft, nfft))
    window = np.sqrt(np.hanning(nfft)).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(padded, nfft)[::hop]
    centers = np.arange(len(frames)) * hop - nfft + nfft // 2
    noise = (centers >= nfft // 2) & (centers < len(audio) - nfft // 2)
    for span in speech:
        # Never use samples near detected speech as a noise-only reference.
        noise &= (centers < span["start"] - 1600) | (centers >= span["end"] + 1600)
    if np.count_nonzero(noise) < 20:
        return audio
    spectrum = np.fft.rfft(frames * window, axis=1)
    power = np.abs(spectrum) ** 2
    floor = np.median(power[noise], axis=0)
    if not np.any(floor > 1e-10):
        return audio
    # Subtract at most a modest amount of stationary noise; preserve weak
    # phonemes with a 0.60 amplitude floor. Do not synthesize missing speech.
    gain = np.sqrt(np.maximum(0.36, 1.0 - 1.2 * floor / (power + 1e-10)))
    filtered = np.fft.irfft(spectrum * gain, n=nfft, axis=1) * window
    result = np.zeros(len(padded), dtype=np.float32)
    weights = np.zeros_like(result)
    squared = window * window
    for i, frame in enumerate(filtered):
        start = i * hop
        result[start : start + nfft] += frame.astype(np.float32)
        weights[start : start + nfft] += squared
    result = result[nfft : nfft + len(audio)]
    weights = weights[nfft : nfft + len(audio)]
    return result / np.maximum(weights, 1e-8)


def suppress_mains_hum(audio: np.ndarray) -> np.ndarray:
    """Reject stationary 50/60 Hz lines, preserving sample count and gain."""
    if audio.ndim != 1 or not 0 < len(audio) <= MAX_SAMPLES:
        raise ValueError("Invalid audio length")
    if not np.isfinite(audio).all():
        raise ValueError("Nonfinite audio")
    # Reflection reduces endpoint discontinuities. Smooth narrow stopbands avoid
    # the broad loss of low vocal frequencies caused by a high-pass filter.
    pad = min(1600, len(audio) - 1)
    padded = np.pad(audio, (pad, pad), mode="reflect")
    frequency = np.fft.rfftfreq(len(padded), 1 / 16_000)
    gain = np.ones_like(frequency)
    for center in (50.0, 60.0):
        offset = np.abs(frequency - center)
        transition = np.clip((offset - 1.0) / 4.0, 0.0, 1.0)
        gain *= 0.5 - 0.5 * np.cos(np.pi * transition)
    filtered = np.fft.irfft(np.fft.rfft(padded) * gain, n=len(padded))
    return filtered[pad : pad + len(audio)].astype(np.float32)


def preprocess_waveform(audio: np.ndarray, profile: str) -> np.ndarray:
    if profile not in AUDIO_PROFILES:
        raise ValueError("Unsupported audio preprocessing profile")
    if profile == "raw":
        if (
            audio.ndim != 1
            or not 0 < len(audio) <= MAX_SAMPLES
            or not np.isfinite(audio).all()
        ):
            raise ValueError("Invalid decoded audio")
        return audio
    if profile == "dehum":
        return suppress_mains_hum(audio)
    cleaned = standard_waveform(audio)
    if profile == "denoise":
        from faster_whisper.vad import get_speech_timestamps

        speech = get_speech_timestamps(
            cleaned, min_silence_duration_ms=400, speech_pad_ms=100
        )
        cleaned = spectral_denoise(cleaned, speech)
    return cleaned


def prepare_waveform(audio: np.ndarray) -> tuple[np.ndarray, bool]:
    """Preserve boundary phonemes in short notes while rejecting absent speech."""
    if len(audio) > SHORT_NOTE_SAMPLES:
        return audio, True
    from faster_whisper.vad import get_speech_timestamps

    if not get_speech_timestamps(audio):
        raise ValueError("No speech detected")
    # Keep the original samples intact. VAD is a gate, not a crop, for short
    # notes; symmetric silence improved quantity recognition on both CI OSes.
    return np.pad(audio, (SHORT_NOTE_PADDING, SHORT_NOTE_PADDING)), False


def segment_bounds(
    samples: int,
    speech: list[dict],
    *,
    target_samples: int = PARAKEET_MAX_SAMPLES,
) -> list[tuple[int, int]]:
    """Prefer full coverage, trimming long VAD silence only when necessary."""
    if not 0 < target_samples <= PARAKEET_MAX_SAMPLES:
        raise ValueError("Invalid segmentation target")
    if not speech:
        raise ValueError("No speech detected")
    if samples <= target_samples:
        return [(0, samples)]
    cuts = [
        (left["end"] + right["start"]) // 2
        for left, right in zip(speech, speech[1:])
        if right["start"] - left["end"] >= 1600
    ]

    def split_region(start: int, stop: int) -> list[tuple[int, int]] | None:
        boundaries = [cut for cut in cuts if start < cut < stop] + [stop]
        bounds = []
        while start < stop:
            end = max(
                (cut for cut in boundaries if start < cut <= start + target_samples),
                default=start,
            )
            if end == start:
                # The target is soft; only a natural boundary can end a chunk.
                end = min(
                    (
                        cut
                        for cut in boundaries
                        if start < cut <= start + PARAKEET_MAX_SAMPLES
                    ),
                    default=start,
                )
            if end == start:
                return None
            bounds.append((start, end))
            start = end
        return bounds

    complete = split_region(0, samples)
    if complete is not None:
        return complete

    # An otherwise valid utterance may be surrounded by many seconds of
    # silence. Only use VAD-based trimming when the full waveform cannot be
    # partitioned; retain all detected speech and a context margin if possible.
    regions = []
    first, last = speech[0]["start"], speech[0]["end"]
    for span in speech[1:]:
        if span["start"] - last >= PARAKEET_MAX_SAMPLES // 2:
            regions.append((first, last))
            first = span["start"]
        last = span["end"]
    regions.append((first, last))
    result = []
    for first, last in regions:
        region = split_region(
            max(0, first - SHORT_NOTE_PADDING),
            min(samples, last + SHORT_NOTE_PADDING),
        )
        if region is None:
            region = split_region(first, last)
        if region is None:
            raise ValueError("Long continuous audio: send shorter notes with pauses")
        result.extend(region)
    return result


def parakeet_chunks(audio: np.ndarray) -> list[np.ndarray]:
    from faster_whisper.vad import get_speech_timestamps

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


def load_transcriber(
    model_dir: Path, engine: str, language: str
) -> Callable[[np.ndarray], str]:
    """Return a local, reusable callable; loading is separate from recognition."""
    if engine == "cohere":
        if language != "es":
            raise ValueError("Experimental Cohere support requires Spanish")
        model_path = model_dir / COHERE_MODEL
        if not model_dir.is_absolute() or not model_path.is_file():
            raise ValueError("A complete local Cohere model is required")
        import crispasr

        if crispasr.__version__ != "0.8.57":
            raise ValueError("Unsupported CrispASR version")
        session = crispasr.Session(
            str(model_path),
            n_threads=min(4, os.cpu_count() or 2),
            backend="cohere_v2",
            use_gpu=False,
        )

        def recognize(audio: np.ndarray) -> str:
            from faster_whisper.vad import get_speech_timestamps

            speech = get_speech_timestamps(
                audio, min_silence_duration_ms=400, speech_pad_ms=100
            )
            bounds = segment_bounds(
                len(audio), speech, target_samples=SHORT_NOTE_SAMPLES
            )
            parts = []
            length = 0
            for start, end in bounds:
                chunk = audio[start:end]
                if len(chunk) <= SHORT_NOTE_SAMPLES:
                    chunk = np.pad(chunk, (SHORT_NOTE_PADDING, SHORT_NOTE_PADDING))
                segments = session.transcribe(chunk, sample_rate=16000, language="es")
                text = " ".join(segment.text.strip() for segment in segments).strip()
                if not any(char.isalnum() for char in text):
                    raise ValueError("Unrecognized speech segment")
                length += len(text) + 1
                if length > 100_000:
                    raise ValueError("Transcription too long")
                parts.append(text)
            return " ".join(parts)

        return recognize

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
    from faster_whisper import WhisperModel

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
    # Decoder-only mode needs PyAV and NumPy, not an ASR engine or model.
    if sys.argv[1:] == ["--check-decoder"]:
        return
    if sys.argv[1:] == ["--decode-wav"]:
        audio = decode_ogg(sys.stdin.buffer.read(MAX_BYTES + 1))
        sys.stdout.buffer.write(encode_wav(audio))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_dir", type=Path)
    parser.add_argument("language", choices=["es", "en", "auto"])
    parser.add_argument(
        "engine",
        choices=["whisper", "parakeet", "cohere"],
        nargs="?",
        default="whisper",
    )
    parser.add_argument("--profile", choices=AUDIO_PROFILES, default="raw")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.engine == "cohere" and args.profile != "raw":
        parser.error("Experimental Cohere support requires raw preprocessing.")
    # Read and validate untrusted audio before spending resources loading weights.
    audio = None if args.check else decode_ogg(sys.stdin.buffer.read(MAX_BYTES + 1))
    recognize = load_transcriber(args.model_dir, args.engine, args.language)
    if args.check:
        return
    text = recognize(preprocess_waveform(audio, args.profile)).strip()
    if not text or len(text) > 100_000:
        raise ValueError("No speech transcribed or transcription too long")
    sys.stdout.write(json.dumps(text, ensure_ascii=True))


if __name__ == "__main__":
    main()
