"""Windows startup errors must be visible without replacing protected state."""

import os
from pathlib import Path

import pytest

from app.desktop_state import DesktopStore, KeylessDesktopStore
from app.windows_dpapi import WindowsDPAPI
from scripts import desktop


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop and DPAPI")
@pytest.mark.parametrize("local_only", [False, True])
def test_corrupt_state_shows_error_without_starting_service_or_overwriting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_only: bool
) -> None:
    from tkinter import messagebox

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    directory = (
        tmp_path
        / "MessageExtractionPipeline"
        / ("DesktopLocalOnly" if local_only else "Desktop")
    )
    store_type = KeylessDesktopStore if local_only else DesktopStore
    store = store_type(directory / "desktop-state.bin", WindowsDPAPI())
    original = store.load_or_create()
    corrupted = bytearray(store.path.read_bytes())
    corrupted[len(corrupted) // 2] ^= 0xFF
    store.path.write_bytes(corrupted)
    sentinel = directory / "demo" / "sentinel.txt"
    sentinel.parent.mkdir()
    sentinel.write_text("synthetic", encoding="utf-8")
    messages: list[str] = []

    def showerror(_title: str, message: str) -> None:
        messages.append(message)

    def unexpected_service(*_args: object, **_kwargs: object) -> None:
        pytest.fail("A corrupt snapshot must not construct the service.")

    monkeypatch.setattr(messagebox, "showerror", showerror)
    monkeypatch.setattr(desktop, "DesktopService", unexpected_service)
    with pytest.raises(SystemExit) as failure:
        desktop.main(local_only=local_only)

    assert messages == [str(failure.value)]
    assert "desktop-state.bin" in messages[0]
    assert directory.name in messages[0]
    assert original.operator_password not in messages[0]
    assert store.path.read_bytes() == corrupted
    assert sentinel.read_text(encoding="utf-8") == "synthetic"

    # Explicit manual recovery is possible; the encrypted original is retained.
    backup = directory / "retained.bin"
    store.path.rename(backup)
    recovered = store.load_or_create()
    assert recovered.mode == "demo"
    assert recovered.profiles.active == "local"
    assert recovered.operator_password != original.operator_password
    assert backup.read_bytes() == corrupted
    assert sentinel.read_text(encoding="utf-8") == "synthetic"


@pytest.mark.skipif(os.name != "nt", reason="Windows single-instance lock")
def test_single_instance_lock_reports_visible_startup_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import msvcrt
    from tkinter import messagebox

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    messages: list[str] = []

    def showerror(_title: str, message: str) -> None:
        messages.append(message)

    def occupied(*_args: object) -> None:
        raise OSError("synthetic lock conflict")

    def unexpected_launch(*_args: object, **_kwargs: object) -> None:
        pytest.fail("A second instance must not launch.")

    monkeypatch.setattr(messagebox, "showerror", showerror)
    monkeypatch.setattr(msvcrt, "locking", occupied)
    monkeypatch.setattr(desktop, "launch", unexpected_launch)
    with pytest.raises(SystemExit) as failure:
        desktop.main()

    assert messages == [str(failure.value)]
    assert "bloqueo" in messages[0]
    assert not (
        tmp_path / "MessageExtractionPipeline" / "Desktop" / "desktop-state.bin"
    ).exists()
