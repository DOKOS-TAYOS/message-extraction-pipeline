"""Optional persistent inference profiles, independent of provider implementations."""

import hashlib
import json
import os
import tempfile
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

if TYPE_CHECKING:
    from app.settings import Settings


class AIProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    provider: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=200)
    base_url: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    fallback_model: str = ""
    timeout_seconds: int = Field(default=35, ge=5, le=600)
    key_env: str = Field(default="", pattern=r"^(MEP_PROFILE_KEY_[A-Z0-9_]+)?$")

    @property
    def local(self) -> bool:
        # Currently only llama_cpp is validated as a loopback-only provider.
        # Unknown/new providers are conservatively treated as remote.
        return self.provider == "llama_cpp"

    def apply(self, settings: "Settings", env: Mapping[str, str]) -> "Settings":
        key = env.get(self.key_env, "") if self.key_env else ""
        if self.key_env and not key:
            raise ValueError("Missing profile credential.")
        if not self.local and not key:
            raise ValueError("Remote profiles require their own credential.")
        result = replace(
            settings,
            ai_provider=self.provider,
            model=self.model,
            ai_base_url=self.base_url,
            api_base=self.openai_base_url,
            fallback=self.fallback_model,
            ai_timeout_seconds=self.timeout_seconds,
            api_key=key if self.provider == "openai" else "",
            ai_api_key=key if self.provider != "openai" else "",
        )
        result.validate_provider(require_key=True)
        return result


class AIProfiles(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1]
    active: str
    profiles: dict[str, AIProfile] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def check_names(self) -> "AIProfiles":
        import re

        if self.active not in self.profiles or any(
            not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", name)
            for name in self.profiles
        ):
            raise ValueError("Invalid profile name or selection.")
        return self

    def apply(
        self, settings: "Settings", env: Mapping[str, str], path: Path
    ) -> "Settings":
        result = self.profiles[self.active].apply(settings, env)
        return replace(result, ai_profile_file=path, ai_profile_name=self.active)


def load_profiles(path: Path) -> tuple[AIProfiles, str]:
    """Return a validated snapshot and a revision for stale-form detection."""
    try:
        with path.open("rb") as stream:
            raw = stream.read(256 * 1024 + 1)
        if len(raw) > 256 * 1024:
            raise ValueError("Profile configuration is too large.")
        return AIProfiles.model_validate_json(raw), hashlib.sha256(raw).hexdigest()
    except (OSError, ValidationError, ValueError):
        # Do not log possibility of sensitive values in malformed files.
        raise ValueError("Invalid or unavailable AI profile configuration.") from None


def save_selection(
    path: Path,
    name: str,
    revision: str,
    settings: "Settings",
    env: Mapping[str, str],
    *,
    allow_remote: bool,
) -> None:
    """Validate a pending selection without changing the running settings."""
    profiles, current_revision = load_profiles(path)
    if current_revision != revision:
        raise ValueError("The configuration changed. Reload the page.")
    profile = profiles.profiles.get(name)
    if profile is None:
        raise ValueError("Unknown AI profile.")
    if not profile.local and not allow_remote:
        raise ValueError("Remote processing requires confirmation.")
    candidate = profile.apply(settings, env)
    candidate.validate()
    # Only the selected profile changes; write atomically, on the same volume.
    # The file stores references, never the resolved credential.
    profiles.active = name
    raw = json.dumps(profiles.model_dump(), indent=2, ensure_ascii=False) + "\n"
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except OSError:
        raise ValueError("Could not save the selected profile.") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
