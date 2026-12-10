"""Check catalog selection without downloading weights or installing packages."""

import sys
from pathlib import Path

import pytest

from scripts import setup_audio


def test_catalog_lists_shortlist_without_retired_distil(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setattr(sys, "argv", ["setup_audio", "--list-models"])
    setup_audio.main()
    output = capsys.readouterr().out
    for name in (
        "cohere-nano",
        "whisper-base",
        "whisper-medium",
        "whisper-es-small",
        "parakeet-v3",
        "whisper-small",
    ):
        assert name + ":" in output
    assert "whisper-es-distil" not in output


@pytest.mark.parametrize(
    "selection",
    [
        ["--model", "whisper-es-distil"],
        ["--model", "cohere-nano", "--mit-weights-only"],
        ["--model", "parakeet-v3", "--mit-weights-only"],
        ["--model", "whisper-es-small", "--mit-weights-only"],
    ],
)
def test_ineligible_models_fail_before_provisioning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, selection: list[str]
) -> None:
    runtime = tmp_path / "runtime"
    monkeypatch.setattr(
        sys, "argv", ["setup_audio", "--directory", str(runtime), *selection]
    )
    with pytest.raises(SystemExit) as exc:
        setup_audio.main()
    assert exc.value.code == 2
    assert not runtime.exists()
