"""Smoke tests for installed layout and Windows script syntax."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.demo import create_examples

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = ROOT / "deployment" / "windows"


def test_installed_launcher_uses_separate_state(tmp_path: Path) -> None:
    state = tmp_path / "state with spaces"
    create_examples(state / "data")
    (state / "config").mkdir()
    shutil.copyfile(ROOT / "config" / "mapping.json", state / "config" / "mapping.json")
    values = {
        "DEMO_MODE": "0",
        "AUTO_ACCEPT": "0",
        "ADMIN_PASSWORD": "test-password-not-for-production",
        "CSRF_SECRET": "c" * 32,
        "META_APP_SECRET": "synthetic-app-secret",
        "META_VERIFY_TOKEN": "synthetic-verify-token",
        "META_PHONE_ID": "123",
        "OPENAI_API_KEY": "synthetic-key",
        "AI_PROVIDER": "openai",
        "OPENAI_BASE_URL": "https://api.openai.com/v1",
        "OUTPUT_FORMAT": "json",
        "DOMAIN": "orders.example.com",
    }
    env_file = state / ".env"
    env_file.write_text(
        "\n".join(f"{key}={value}" for key, value in values.items()),
        encoding="utf-8",
    )
    if os.name == "posix":
        env_file.chmod(0o600)
    env = {key: value for key, value in os.environ.items() if key not in values}
    for mode in ("preflight", "check", "proxy"):
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(WINDOWS / "launch.py"),
                mode,
                "--state-dir",
                str(state),
            ],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        if mode == "preflight":
            assert not (state / "data" / "orders.sqlite3").exists()
    assert (state / "data" / "orders.sqlite3").is_file()
    caddy = (state / "Caddyfile.local").read_text(encoding="utf-8")
    assert "path /webhook" in caddy and "/api" not in caddy

    # Invalid business files fail before touching the database.
    database = state / "data" / "orders.sqlite3"
    original = database.read_bytes()
    (state / "config" / "mapping.json").write_text("{}", encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            str(WINDOWS / "launch.py"),
            "preflight",
            "--state-dir",
            str(state),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode != 0
    assert database.read_bytes() == original


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell parser")
def test_powershell_scripts_parse_without_execution() -> None:
    command = """
$ErrorActionPreference = 'Stop'
foreach ($file in Get-ChildItem -LiteralPath $env:MEP_PS_DIR -Filter '*.ps1') {
    $tokens = $null
    $errors = $null
    [System.Management.Automation.Language.Parser]::ParseFile(
        $file.FullName, [ref]$tokens, [ref]$errors
    ) | Out-Null
    if ($errors.Count -gt 0) { throw ($errors | Out-String) }
}
"""
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        env={**os.environ, "MEP_PS_DIR": str(WINDOWS)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
