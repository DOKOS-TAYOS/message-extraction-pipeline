"""Exercise the actual sequential local production path on pinned voice fixtures."""

import argparse
import json
import os
import time
from pathlib import Path

from app.audio import AUDIO_BATCH_TIMEOUT, transcribe_with_contrast
from app.settings import Settings
from scripts.evaluate_audio_corpus import audio_path, load_corpus


def no_reservation() -> None:
    raise AssertionError("Local-only contrast must not reserve a remote call")


def no_usage(model: str, usage: dict[str, int]) -> None:
    raise AssertionError("Local-only contrast must not record cloud usage")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path)
    args = parser.parse_args()
    runtime = args.runtime.resolve(strict=True)
    manifest = args.manifest.resolve(strict=True)
    python = (
        runtime / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    settings = Settings(
        audio_python=str(python),
        audio_engine="parakeet",
        audio_model_dir=str(runtime / "models" / "parakeet-v3"),
        audio_secondary_engine="whisper",
        audio_secondary_model_dir=str(runtime / "models" / "whisper-base"),
        audio_secondary_policy="always",
        audio_language="es",
    )
    records = load_corpus(manifest, ["original"])
    selected = [record for record in records if record["id"] in {"A02", "A07"}]
    if len(selected) != 2:
        raise ValueError("Expected the two consented contrast fixtures")
    for record in selected:
        data = audio_path(manifest.parent, record["variants"]["original"]).read_bytes()
        started = time.monotonic()
        result = transcribe_with_contrast(
            settings,
            data,
            started + AUDIO_BATCH_TIMEOUT,
            no_reservation,
            no_usage,
        )
        assert result.primary and result.alternate
        assert result.status in {
            "lexical_agreement",
            "disagreement",
            "critical_disagreement",
        }
        print(
            json.dumps(
                {
                    "id": record["id"],
                    "status": result.status,
                    "primary": result.primary,
                    "alternate": result.alternate,
                    "cold_pair_seconds": round(time.monotonic() - started, 3),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
