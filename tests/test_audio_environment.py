"""The offline subprocess environment is identical across its consumers."""

import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from app.audio_environment import local_environment
from scripts import audio_smoke, evaluate_audio_corpus, setup_audio


def test_audio_subprocess_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "OPENAI_API_KEY",
        "META_MEDIA_TOKEN",
        "AUDIO_API_KEY",
        "HF_TOKEN",
        "HTTPS_PROXY",
        "PYTHONPATH",
    ):
        monkeypatch.setenv(key, "synthetic-not-a-credential")
    monkeypatch.setenv("OMP_NUM_THREADS", "99")
    inherited = {
        key: os.environ[key]
        for key in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "TMPDIR")
        if key in os.environ
    }
    expected = {
        **inherited,
        "HF_HUB_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "CUDA_VISIBLE_DEVICES": "",
        "OMP_NUM_THREADS": "4",
    }
    assert local_environment() == expected
    assert setup_audio.local_environment() == expected
    assert evaluate_audio_corpus.local_environment() == expected


@pytest.mark.parametrize("module", [setup_audio, evaluate_audio_corpus, audio_smoke])
def test_audio_cli_preserves_direct_isolated_execution(
    module: ModuleType, tmp_path: Path
) -> None:
    script = Path(module.__file__).resolve()
    result = subprocess.run(
        [sys.executable, "-I", str(script), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert "usage:" in result.stdout
