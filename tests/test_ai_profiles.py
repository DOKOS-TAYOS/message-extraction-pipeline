"""Persistent selection must never hot-switch or leak another profile's key."""

import hashlib
import hmac
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.ai_profiles import load_profiles
from app.main import create_app
from app.settings import Settings
from scripts.demo import create_examples


@pytest.fixture
def configured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    create_examples(tmp_path)
    path = tmp_path / "ai-profiles.json"
    example = Path(__file__).resolve().parents[1] / "config/ai-profiles.example.json"
    path.write_bytes(example.read_bytes())
    monkeypatch.setenv("MEP_AI_PROFILES_FILE", str(path))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ADMIN_PASSWORD", "test-password-not-for-production")
    monkeypatch.setenv("CSRF_SECRET", "c" * 32)
    monkeypatch.setenv("OPENAI_API_KEY", "unused-legacy-test")
    monkeypatch.setenv("MEP_PROFILE_KEY_OPENAI", "synthetic-test-credential")
    return path


def test_profile_overrides_model_but_does_not_inherit_credentials(configured: Path):
    s = Settings.from_env()
    assert s.ai_provider == "llama_cpp"
    assert s.ai_base_url == "http://127.0.0.1:8080/v1"
    assert s.model == "local-orders"
    assert s.ai_timeout_seconds == 120
    assert s.api_key == s.ai_api_key == s.fallback == ""
    data = json.loads(configured.read_text())
    data["active"] = "cloud"
    configured.write_text(json.dumps(data))
    remote = Settings.from_env()
    assert remote.ai_provider == "openai"
    assert remote.api_key == "synthetic-test-credential"
    assert remote.ai_api_key == remote.ai_base_url == ""
    assert remote.ai_timeout_seconds == 35
    assert s.ai_provider == "llama_cpp"


def test_no_implicit_cloud_key(configured: Path, monkeypatch: pytest.MonkeyPatch):
    data = json.loads(configured.read_text())
    data["active"] = "cloud"
    configured.write_text(json.dumps(data))
    monkeypatch.delenv("MEP_PROFILE_KEY_OPENAI")
    with pytest.raises(ValueError, match="Missing profile credential"):
        Settings.from_env()


@pytest.mark.parametrize(
    "change", [{"api_key": "test-not-a-real-key"}, {"timeout_seconds": "35"}]
)
def test_bad_profiles_rejected_without_values_in_errors(configured: Path, change: dict):
    data = json.loads(configured.read_text())
    data["profiles"]["cloud"].update(change)
    configured.write_text(json.dumps(data))
    with pytest.raises(
        ValueError, match="Invalid or unavailable AI profile configuration"
    ) as exc:
        Settings.from_env()
    assert "test-not-a-real-key" not in str(exc.value)


def test_profile_page_persists_only_after_authenticated_confirmed_post(
    configured: Path,
):
    s = Settings.from_env()
    auth = (s.admin_user, s.admin_password)
    token = hmac.new(
        s.csrf_secret.encode(), s.admin_user.encode(), hashlib.sha256
    ).hexdigest()
    _, revision = load_profiles(configured)
    form = {"csrf": token, "profile": "cloud", "revision": revision}
    app = create_app(s, start_worker=False)
    with TestClient(app) as client:
        assert client.get("/settings/ai").status_code == 401
        assert client.post("/settings/ai", data=form).status_code == 401
        response = client.get("/settings/ai", auth=auth)
        assert response.status_code == 200
        assert "local-orders" in response.text
        assert "synthetic-test-credential" not in response.text
        assert (
            client.post(
                "/settings/ai", data={**form, "csrf": "bad"}, auth=auth
            ).status_code
            == 403
        )
        assert client.post("/settings/ai", data=form, auth=auth).status_code == 409
        assert load_profiles(configured)[0].active == "local"
        response = client.post(
            "/settings/ai",
            data={**form, "allow_remote": "1"},
            auth=auth,
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert "Cambio pendiente" in client.get("/settings/ai", auth=auth).text
        assert s.ai_provider == "llama_cpp"
        assert (
            client.post(
                "/settings/ai", data={**form, "allow_remote": "1"}, auth=auth
            ).status_code
            == 409
        )
    assert "synthetic-test-credential" not in configured.read_text()
    restarted = Settings.from_env()
    assert restarted.ai_provider == "openai"
    assert restarted.ai_profile_name == "cloud"
    with TestClient(create_app(restarted, start_worker=False)) as client:
        assert "Cambio pendiente" not in client.get("/settings/ai", auth=auth).text
        _, revision = load_profiles(configured)
        assert (
            client.post(
                "/settings/ai",
                data={"csrf": token, "profile": "local", "revision": revision},
                auth=auth,
                follow_redirects=False,
            ).status_code
            == 303
        )
    assert Settings.from_env().ai_provider == "llama_cpp"


def test_invalid_candidate_does_not_replace_saved_profile(
    configured: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("MEP_PROFILE_KEY_OPENAI")
    s = Settings.from_env()
    auth = (s.admin_user, s.admin_password)
    token = hmac.new(
        s.csrf_secret.encode(), s.admin_user.encode(), hashlib.sha256
    ).hexdigest()
    original = configured.read_bytes()
    _, revision = load_profiles(configured)
    with TestClient(create_app(s, start_worker=False)) as client:
        assert (
            client.post(
                "/settings/ai",
                data={
                    "csrf": token,
                    "profile": "cloud",
                    "revision": revision,
                    "allow_remote": "1",
                },
                auth=auth,
            ).status_code
            == 409
        )
    assert configured.read_bytes() == original
