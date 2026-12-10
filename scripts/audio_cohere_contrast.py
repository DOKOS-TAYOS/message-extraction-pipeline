"""Run both local contrast orders on the public synthetic fixture."""

import argparse
import os
import time
from pathlib import Path

from app.audio import AUDIO_BATCH_TIMEOUT, transcribe_with_contrast
from app.audio_agreement import agreement_tokens, compare
from app.settings import Settings


def no_reservation() -> None:
    raise AssertionError("Local-only contrast must not reserve a remote call")


def no_usage(model: str, usage: dict[str, int]) -> None:
    raise AssertionError("Local-only contrast must not record cloud usage")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument(
        "--partner", choices=["parakeet-v3", "whisper-medium"], default="parakeet-v3"
    )
    args = parser.parse_args()
    runtime = args.runtime.resolve(strict=True)
    python = (
        runtime / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    fixture = (
        Path(__file__).resolve().parents[1]
        / "tests"
        / "fixtures"
        / "synthetic-voice.ogg"
    )
    data = fixture.read_bytes()
    partner = "parakeet" if args.partner == "parakeet-v3" else "whisper"
    models = {"cohere": "cohere-nano", partner: args.partner}
    expected = agreement_tokens("Dos cajas de leche")
    for primary, secondary in (("cohere", partner), (partner, "cohere")):
        settings = Settings(
            audio_python=str(python),
            audio_engine=primary,
            audio_model_dir=str(runtime / "models" / models[primary]),
            audio_secondary_engine=secondary,
            audio_secondary_model_dir=str(runtime / "models" / models[secondary]),
            audio_secondary_policy="always",
            audio_language="es",
        )
        started = time.monotonic()
        result = transcribe_with_contrast(
            settings, data, started + AUDIO_BATCH_TIMEOUT, no_reservation, no_usage
        )
        assert result.primary_engine == primary
        assert result.secondary_engine == secondary
        assert result.alternate is not None
        cohere = result.primary if primary == "cohere" else result.alternate
        other = result.alternate if primary == "cohere" else result.primary
        assert agreement_tokens(cohere) == expected
        other_exact = agreement_tokens(other) == expected
        if partner == "parakeet":
            assert other_exact
        comparison = compare(
            {"hypothesis": result.primary, "status": "ok"},
            {"hypothesis": result.alternate, "status": "ok"},
        )
        expected_status = (
            "critical_disagreement"
            if comparison.get("critical_hint")
            else comparison["status"]
        )
        assert result.status == expected_status
        elapsed = time.monotonic() - started
        print(
            f"{primary}/{secondary}: {result.status}, {elapsed:.2f}s; "
            f"{args.partner} exact={other_exact}, transcript={ascii(other)}"
        )


if __name__ == "__main__":
    main()
