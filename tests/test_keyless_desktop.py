"""Restricted desktop configuration, with no external service or real data."""

import pytest

from app.desktop_state import DesktopState, DesktopStore, KeylessDesktopStore


class TestCipher:
    """Identity cipher only for these synthetic persistence tests."""

    __test__ = False

    def protect(self, data: bytes) -> bytes:
        return data

    def unprotect(self, data: bytes) -> bytes:
        return data


def configure(state, *, slot="local", key=""):
    local = slot == "local"
    return state.configure(
        mode="connected",
        slot=slot,
        provider="llama_cpp" if local else "openai",
        model="fixture",
        endpoint="http://127.0.0.1:8080/v1" if local else "https://api.openai.com/v1",
        fallback="",
        timeout=120,
        credential=key,
        clear_credential=False,
        allow_remote=not local,
    )


def test_local_connected_configuration_persists(tmp_path):
    store = KeylessDesktopStore(tmp_path / "state", TestCipher())
    initial = store.load_or_create()
    connected = configure(initial)
    store.save(connected)
    assert store.load() == connected
    settings = connected.settings(tmp_path, tmp_path / "mapping.json")
    assert not settings.demo
    assert settings.ai_provider == "llama_cpp"
    assert not settings.api_key and not settings.ai_api_key
    assert not settings.meta_secret and not settings.meta_verify


def test_reject_cloud_even_when_inactive(tmp_path):
    store = KeylessDesktopStore(tmp_path / "state", TestCipher())
    initial = store.load_or_create()
    cloud = configure(initial, slot="cloud", key="synthetic-key")
    with pytest.raises(ValueError):
        store.save(cloud)
    local_selected = configure(cloud)
    with pytest.raises(ValueError):
        store.save(local_selected)
    assert store.load() == initial


def test_local_api_key_is_rejected(tmp_path):
    store = KeylessDesktopStore(tmp_path / "state", TestCipher())
    initial = store.load_or_create()
    with pytest.raises(ValueError):
        store.save(configure(initial, key="synthetic-local-key"))
    assert store.load() == initial


def test_disabled_meta_credentials_are_rejected(tmp_path):
    store = KeylessDesktopStore(tmp_path / "state", TestCipher())
    initial = store.load_or_create()
    meta = initial.configure_whatsapp("12345", "a" * 32, allow_public=True)
    for state in (meta, meta.disable_whatsapp()):
        with pytest.raises(ValueError):
            store.save(state)
    assert store.load() == initial


def test_incompatible_state_rejected_without_overwriting(tmp_path):
    path = tmp_path / "state"
    ordinary = DesktopStore(path, TestCipher())
    state = configure(DesktopState.initial(), slot="cloud", key="synthetic-key")
    ordinary.save(state)
    previous = path.read_bytes()
    with pytest.raises(ValueError):
        KeylessDesktopStore(path, TestCipher()).load_or_create()
    assert path.read_bytes() == previous
    assert ordinary.load() == state


def test_revalidates_loopback_endpoint():
    state = DesktopState.initial()
    state.profiles.profiles["local"].base_url = "https://example.invalid/v1"
    with pytest.raises(ValueError):
        state.require_keyless_local()


def test_service_rejects_external_configuration_before_listeners(tmp_path, monkeypatch):
    from app import desktop_service

    def unexpected_listener(*_args):
        pytest.fail("A restricted service must reject the state before binding.")

    monkeypatch.setattr(desktop_service, "_listener", unexpected_listener)
    data = tmp_path / "not-created"
    service = desktop_service.DesktopService(
        data, tmp_path / "mapping.json", local_only=True
    )
    state = configure(DesktopState.initial(), slot="cloud", key="synthetic-key")
    with pytest.raises(ValueError, match="keyless local"):
        service.start(state)
    assert not data.exists()
    assert not service.running
