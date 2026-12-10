"""Synthetic-only installed audio probe, executed by a LocalService test task."""

import argparse
import hashlib
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import TextIO


def qualify(release: Path, root: Path, diagnostics: TextIO) -> None:
    def stage(message: str) -> None:
        print(message, file=diagnostics, flush=True)

    runtime = root / "runtime"
    python = runtime / "venv" / "Scripts" / "python.exe"

    # The optional runtime must not depend on either replaceable release slot.
    stage("checking independent base Python")
    result = subprocess.run(
        [str(python), "-I", "-c", "import sys; print(sys.base_prefix)"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    if not Path(result.stdout.strip()).samefile(root / "python" / "tools"):
        raise AssertionError("Optional base Python is not independent")
    stage("checking runtime permissions")
    for directory in (
        root,
        root / "python" / "tools",
        runtime,
        runtime / "venv" / "Scripts",
        runtime / "models" / "cohere-nano",
        runtime / "models" / "parakeet-v3",
    ):
        try:
            with (directory / "unexpected-write").open("x", encoding="ascii"):
                pass
        except PermissionError:
            continue
        raise AssertionError("LocalService can modify the optional runtime")

    for path in (
        root / "python" / "tools" / "python.exe",
        python,
        runtime / "models" / "cohere-nano" / "cohere-transcribe-2-nano-q8_0.gguf",
        runtime / "models" / "parakeet-v3" / "encoder.int8.onnx",
    ):
        with path.open("rb") as stream:
            assert stream.read(1)
        try:
            # Opening with write access without changing the existing bytes
            # tests permissions on files as well as their parent directories.
            with path.open("r+b"):
                pass
        except PermissionError:
            continue
        raise AssertionError("LocalService can write an optional runtime file")

    stage("importing installed application")
    sys.path.insert(0, str(release))
    from app.audio import AUDIO_BATCH_TIMEOUT, transcribe_with_contrast
    from app.audio_agreement import agreement_tokens
    from app.settings import Settings

    stage("verifying synthetic fixture")
    data = (root / "synthetic-voice.ogg").read_bytes()
    assert hashlib.sha256(data).hexdigest() == (
        "f83ba4a587f9b4d783931e70c080cfde02733d49368757c8b82e13e0457aa07b"
    )

    def no_reservation() -> None:
        raise AssertionError("Local audio must not reserve an API call")

    def no_usage(model: str, usage: dict[str, int]) -> None:
        raise AssertionError("Local audio must not report cloud usage")

    settings = Settings(
        audio_python=str(python),
        audio_engine="cohere",
        audio_model_dir=str(runtime / "models" / "cohere-nano"),
        audio_secondary_engine="parakeet",
        audio_secondary_model_dir=str(runtime / "models" / "parakeet-v3"),
        audio_language="es",
        audio_secondary_policy="always",
    )
    stage("running installed application contrast")
    try:
        result = transcribe_with_contrast(
            settings,
            data,
            time.monotonic() + AUDIO_BATCH_TIMEOUT,
            no_reservation,
            no_usage,
        )
        expected = agreement_tokens("Dos cajas de leche")
        assert result.alternate is not None
        assert agreement_tokens(result.primary) == expected
        assert agreement_tokens(result.alternate) == expected
        assert result.status == "lexical_agreement"
    except Exception:
        # Only the public synthetic fixture enters these diagnostic children.
        # Production still suppresses worker stderr and never logs transcripts.
        env = {
            key: os.environ[key]
            for key in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "TMPDIR")
            if key in os.environ
        }
        env.update(
            HF_HUB_OFFLINE="1",
            HF_HUB_DISABLE_TELEMETRY="1",
            TRANSFORMERS_OFFLINE="1",
            CUDA_VISIBLE_DEVICES="",
            OMP_NUM_THREADS="4",
        )
        for engine, name in (("cohere", "cohere-nano"), ("parakeet", "parakeet-v3")):
            stage(f"diagnostic isolated {engine}")
            try:
                child = subprocess.run(
                    [
                        str(python),
                        "-I",
                        str(release / "app" / "audio_worker.py"),
                        str(runtime / "models" / name),
                        "es",
                        engine,
                        "--profile",
                        "raw",
                    ],
                    input=data,
                    capture_output=True,
                    env=env,
                    timeout=45,
                    check=False,
                )
                stage(f"exit={child.returncode}")
                stage(child.stderr[-4096:].decode("utf-8", errors="replace"))
                stage(child.stdout[:1024].decode("utf-8", errors="replace"))
            except Exception:
                traceback.print_exc(file=diagnostics)
        raise
    stage("qualification passed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True, type=Path)
    parser.add_argument("--qualification", required=True, type=Path)
    parser.add_argument("--diagnostics", required=True, type=Path)
    args = parser.parse_args()
    with args.diagnostics.open("x", encoding="utf-8") as diagnostics:
        try:
            qualify(
                args.release.resolve(strict=True),
                args.qualification.resolve(strict=True),
                diagnostics,
            )
        except Exception:
            traceback.print_exc(file=diagnostics)
            raise


if __name__ == "__main__":
    main()
