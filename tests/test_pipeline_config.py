"""Tests for declarative runtime configuration and backward compatibility."""

import json
from pathlib import Path

import pytest

from app.llm import PROMPT_VERSION, prompt_version
from app.pipeline_config import load_pipeline_config, read_task_instructions
from app.settings import Settings


def test_toml_overrides_legacy_nonsensitive_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MEP_ENV_FILE", raising=False)
    monkeypatch.delenv("MEP_PIPELINE_FILE", raising=False)
    monkeypatch.setenv("OUTPUT_FORMAT", "xlsx")
    monkeypatch.setenv("OPENAI_MODEL", "legacy")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-secret")
    monkeypatch.setenv("SALES_SECRET", "s" * 32)
    (tmp_path / "instructions.txt").write_text("Use local aliases.", encoding="utf-8")
    (tmp_path / "pipeline.toml").write_text(
        """
[inputs]
whatsapp_phone_id = "123"
whatsapp = { second = "456" }
json = { sales = "SALES_SECRET" }
[output]
format = "json"
[ai]
provider = "openai"
model = "configured"
[processing]
debounce_seconds = 3
auto_accept = false
[task]
instructions_file = "instructions.txt"
""",
        encoding="utf-8",
    )
    settings = Settings.from_env()
    assert settings.output_format == "json"
    assert settings.model == "configured"
    assert settings.api_key == "synthetic-secret"
    assert settings.meta_phone_id == "123"
    assert json.loads(settings.whatsapp_sources) == {"second": "456"}
    assert json.loads(settings.json_sources) == {"sales": "SALES_SECRET"}
    assert settings.debounce == 3 and settings.auto_accept is False
    assert settings.extra_instructions == "Use local aliases."
    assert prompt_version(settings).startswith(PROMPT_VERSION + "+")
    (tmp_path / "pipeline.toml").unlink()
    legacy = Settings.from_env()
    assert legacy.output_format == "xlsx"


@pytest.mark.parametrize(
    "content",
    [
        '[ai]\napi_key = "secret"',
        "[ai]\nmodel = 123",
        "[inputs]\njson = { mail = 123 }",
        '[processing]\nauto_accept = "false"',
        "[unrecognized]\nvalue = 1",
        'ai = "not a table"',
    ],
)
def test_unknown_or_invalid_settings_fail_closed(tmp_path: Path, content: str) -> None:
    path = tmp_path / "pipeline.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        load_pipeline_config(path)


def test_explicit_missing_config_is_not_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEP_PIPELINE_FILE", str(tmp_path / "missing.toml"))
    with pytest.raises(ValueError, match="MEP_PIPELINE_FILE"):
        Settings.from_env()


def test_instruction_size_and_version(tmp_path: Path) -> None:
    assert prompt_version(Settings()) == PROMPT_VERSION
    assert prompt_version(Settings(extra_instructions="one")) != prompt_version(
        Settings(extra_instructions="two")
    )
    path = tmp_path / "instructions.txt"
    path.write_text("a" * 16_001, encoding="utf-8")
    with pytest.raises(ValueError):
        read_task_instructions(str(path))
