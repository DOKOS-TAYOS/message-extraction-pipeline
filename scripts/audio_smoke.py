"""Run the real local CPU transcriber against a short, synthetic Spanish fixture."""

import argparse
import re
import sys
import time
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.audio_smoke_common import run_synthetic  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--engine", choices=["whisper", "parakeet"], default="whisper")
    parser.add_argument(
        "--profile", choices=["raw", "standard", "denoise", "dehum"], default="raw"
    )
    args = parser.parse_args()
    runtime = args.runtime.resolve(strict=True)
    text, start = run_synthetic(runtime, runtime / "model", args.engine, args.profile)
    if (
        not isinstance(text, str)
        or not re.search(r"\b(dos|2)\b", text.lower())
        or not re.search(r"\bcajas\b", text.lower())
        or not re.search(r"\bleche\b", text.lower())
    ):
        raise SystemExit(f"Synthetic voice recognition mismatch: {text!r}")
    print(
        f"CPU audio smoke passed in {time.monotonic() - start:.2f} seconds "
        f"(synthetic input: {text!r})."
    )


if __name__ == "__main__":
    main()
