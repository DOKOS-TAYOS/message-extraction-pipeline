"""Synthetic-only installed audio probe, executed by a LocalService test task."""

import argparse
import hashlib
import subprocess
import sys
import time
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True, type=Path)
    parser.add_argument("--qualification", required=True, type=Path)
    args = parser.parse_args()
    release = args.release.resolve(strict=True)
    root = args.qualification.resolve(strict=True)
    runtime = root / "runtime"
    python = runtime / "venv" / "Scripts" / "python.exe"

    # The optional runtime must not depend on either replaceable release slot.
    result = subprocess.run(
        [str(python), "-I", "-c", "import sys; print(sys.base_prefix)"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert Path(result.stdout.strip()).resolve() == (root / "python/tools").resolve()
    for directory in (root, runtime, runtime / "models" / "cohere-nano"):
        try:
            with (directory / "unexpected-write").open("x", encoding="ascii"):
                pass
        except PermissionError:
            continue
        raise AssertionError("LocalService can modify the optional runtime")

    sys.path.insert(0, str(release))
    from app.audio import AUDIO_BATCH_TIMEOUT, transcribe_with_contrast
    from app.audio_agreement import agreement_tokens
    from app.settings import Settings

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


if __name__ == "__main__":
    main()
