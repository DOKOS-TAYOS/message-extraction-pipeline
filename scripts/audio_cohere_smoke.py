"""Exercise the actual isolated Cohere worker on a public synthetic fixture."""

import argparse
import time
from pathlib import Path

from app.audio_agreement import agreement_tokens
from scripts.audio_smoke_common import run_synthetic


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    args = parser.parse_args()
    runtime = args.runtime.resolve(strict=True)
    text, started = run_synthetic(
        runtime, runtime / "models" / "cohere-nano", "cohere", "raw"
    )
    print(f"Synthetic worker output: {ascii(text)}")
    if not isinstance(text, str) or agreement_tokens(text) != agreement_tokens(
        "Dos cajas de leche"
    ):
        raise ValueError("Synthetic Cohere quantity/unit/product check failed")
    elapsed = time.monotonic() - started
    print(f"Cohere isolated worker smoke passed in {elapsed:.2f}s")


if __name__ == "__main__":
    main()
