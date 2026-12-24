"""Keep local dotenv files and live service credentials out of the test suite."""

import os
import re
from collections.abc import Iterator
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_app_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    template = (Path(__file__).resolve().parents[1] / ".env.example").read_text(
        encoding="utf-8"
    )
    keys = re.findall(r"^([A-Z][A-Z0-9_]*)=", template, re.MULTILINE)
    for key in [
        *keys,
        "MAPPING_FILE",
        "MEP_ENV_FILE",
        "PYTHON_DOTENV_DISABLED",
        *(key for key in os.environ if key.startswith("MEP_PROFILE_KEY_")),
    ]:
        # Record even originally absent keys so dotenv writes are undone on teardown.
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key)
    empty = tmp_path / "test.env"
    empty.write_text("", encoding="utf-8")
    empty.chmod(0o600)
    monkeypatch.setenv("MEP_ENV_FILE", str(empty))
    yield
