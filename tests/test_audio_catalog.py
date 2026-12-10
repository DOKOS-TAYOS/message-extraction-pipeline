"""Check catalog selection without downloading weights or installing packages."""

import json
import subprocess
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
        ["--model", "cohere-nano", "--max-model-bytes", "0"],
        ["--decoder-only", "--max-model-bytes", "2500000000"],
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


def test_aggregate_model_budget() -> None:
    sizes = {"cohere-nano": 504_498_240, "whisper-medium": 1_530_571_713}
    setup_audio.check_model_budget(sizes, 2_500_000_000)
    setup_audio.check_model_budget(sizes, sum(sizes.values()))
    with pytest.raises(ValueError, match="budget"):
        setup_audio.check_model_budget(
            {**sizes, "parakeet-v3": 671_000_000}, 2_500_000_000
        )


def test_asset_metadata_uses_pinned_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        assert kwargs["timeout"] == 120
        specs = json.loads(command[-1])
        assert specs == {
            "cohere-nano": [
                setup_audio.MODELS["cohere-nano"][2],
                setup_audio.MODELS["cohere-nano"][3],
                [setup_audio.COHERE_MODEL],
            ]
        }
        return subprocess.CompletedProcess(
            command, 0, stdout=json.dumps({"cohere-nano": setup_audio.COHERE_BYTES})
        )

    monkeypatch.setattr(setup_audio.subprocess, "run", fake_run)
    assert setup_audio.model_asset_sizes(Path("python"), ["cohere-nano"]) == {
        "cohere-nano": setup_audio.COHERE_BYTES
    }


def test_installed_asset_bytes_excludes_other_files(tmp_path: Path) -> None:
    (tmp_path / "model.bin").write_bytes(b"abc")
    (tmp_path / "README.md").write_bytes(b"license information")
    assert setup_audio.installed_asset_bytes(tmp_path, ["model.bin", "missing"]) == 3


def test_catalog_direct_isolated_entrypoint(tmp_path: Path) -> None:
    script = Path(setup_audio.__file__).resolve()
    result = subprocess.run(
        [sys.executable, "-I", str(script), "--list-models"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert "cohere-nano:" in result.stdout
    assert "parakeet-v3:" in result.stdout
