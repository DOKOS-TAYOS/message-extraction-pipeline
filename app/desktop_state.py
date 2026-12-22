"""Per-user desktop configuration; no environment or service-account inheritance."""

import json
import os
import re
import secrets
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Generic, Literal, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.ai_profiles import AIProfile, AIProfiles
from app.settings import Settings

INGRESS_KEY = "MEP_DESKTOP_INGRESS_SECRET"
SLOTS = ("local", "cloud")
CLOUD_PROVIDERS = ("openai", "anthropic", "chat_completions", "azure_openai")
OPENAI_URL = "https://api.openai.com/v1"
LIMIT = 512 * 1024


class Cipher(Protocol):
    def protect(self, data: bytes) -> bytes: ...
    def unprotect(self, data: bytes) -> bytes: ...


class DesktopWhatsApp(BaseModel):
    """User-owned Meta text-receiving credentials, retained when disabled."""

    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = True
    phone_id: str = Field(pattern=r"^[0-9]{5,32}$")
    app_secret: str = Field(min_length=32, max_length=256, repr=False)
    verify_token: str = Field(min_length=32, max_length=128, repr=False)

    @model_validator(mode="after")
    def check_credentials(self) -> "DesktopWhatsApp":
        for secret in (self.app_secret, self.verify_token):
            if not secret.isascii() or any(not 33 <= ord(c) <= 126 for c in secret):
                raise ValueError("Invalid Meta credential.")
        if self.app_secret == self.verify_token:
            raise ValueError("Meta credentials must be independent.")
        return self


class DesktopState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1] = 1
    mode: Literal["demo", "connected"] = "demo"
    profiles: AIProfiles
    keys: dict[str, str] = Field(default_factory=dict, repr=False)
    operator_password: str = Field(min_length=16, repr=False)
    csrf_secret: str = Field(min_length=32, repr=False)
    ingress_secret: str = Field(min_length=32, repr=False)
    whatsapp: DesktopWhatsApp | None = None

    @classmethod
    def initial(cls) -> "DesktopState":
        return cls(
            profiles=AIProfiles(
                version=1,
                active="local",
                profiles={
                    "local": AIProfile(
                        provider="llama_cpp",
                        model="local-orders",
                        base_url="http://127.0.0.1:8080/v1",
                        timeout_seconds=120,
                    )
                },
            ),
            operator_password=secrets.token_urlsafe(24),
            csrf_secret=secrets.token_hex(32),
            ingress_secret=secrets.token_hex(32),
        )

    @model_validator(mode="after")
    def check_slots(self) -> "DesktopState":
        if "local" not in self.profiles.profiles:
            raise ValueError("A local profile is required.")
        references = set()
        for name, profile in self.profiles.profiles.items():
            if name not in SLOTS or profile.local != (name == "local"):
                raise ValueError("Invalid desktop inference slot.")
            if not profile.local and profile.provider not in CLOUD_PROVIDERS:
                raise ValueError("Unsupported desktop cloud provider.")
            if profile.key_env:
                if profile.key_env != f"MEP_PROFILE_KEY_DESKTOP_{name.upper()}":
                    raise ValueError("Invalid desktop credential reference.")
                references.add(profile.key_env)
            # Validate provider configuration without network probes.
            profile.apply(Settings(), self.keys)
        if set(self.keys) != references or len(set(self.keys.values())) != len(
            self.keys
        ):
            raise ValueError("Unexpected or reused desktop credential.")
        if len({self.operator_password, self.csrf_secret, self.ingress_secret}) != 3:
            raise ValueError("Desktop authentication secrets must be independent.")
        if any(
            key in {self.operator_password, self.csrf_secret, self.ingress_secret}
            for key in self.keys.values()
        ):
            raise ValueError("Desktop inference secrets must be independent.")
        if self.whatsapp:
            secrets_used = {
                self.operator_password,
                self.csrf_secret,
                self.ingress_secret,
                *self.keys.values(),
            }
            if {self.whatsapp.app_secret, self.whatsapp.verify_token} & secrets_used:
                raise ValueError(
                    "Meta credentials must be independent of other credentials."
                )
        return self

    def configure(
        self,
        *,
        mode: Literal["demo", "connected"],
        slot: Literal["local", "cloud"],
        provider: str,
        model: str,
        endpoint: str,
        fallback: str,
        timeout: int,
        credential: str,
        clear_credential: bool,
        allow_remote: bool,
    ) -> "DesktopState":
        if slot == "cloud" and not allow_remote:
            raise ValueError("Remote processing requires confirmation.")
        if (slot == "local" and provider != "llama_cpp") or (
            slot == "cloud" and provider not in CLOUD_PROVIDERS
        ):
            raise ValueError("Provider does not match the selected slot.")
        if clear_credential and credential:
            raise ValueError("Choose either replacement or removal of the key.")
        if credential and (
            len(credential) > 8192
            or not credential.isascii()
            or any(ord(char) < 33 or ord(char) > 126 for char in credential)
        ):
            raise ValueError("Invalid API key format.")
        endpoint = endpoint.strip()
        base_url = "" if provider == "openai" else endpoint
        openai_base_url = (
            (endpoint or OPENAI_URL) if provider == "openai" else OPENAI_URL
        )
        key_ref = f"MEP_PROFILE_KEY_DESKTOP_{slot.upper()}"
        previous = self.profiles.profiles.get(slot)
        same_destination = previous is not None and (
            previous.provider,
            previous.base_url,
            previous.openai_base_url,
        ) == (provider, base_url, openai_base_url)
        # A blank entry retains a key only for precisely the same destination.
        # Never send an old provider's credential to a newly entered endpoint.
        keys = dict(self.keys)
        if credential:
            keys[key_ref] = credential
        elif clear_credential or not same_destination:
            keys.pop(key_ref, None)
        profiles = dict(self.profiles.profiles)
        profiles[slot] = AIProfile(
            provider=provider,
            model=model.strip(),
            base_url=base_url,
            openai_base_url=openai_base_url,
            fallback_model=fallback.strip(),
            timeout_seconds=timeout,
            key_env=key_ref if key_ref in keys else "",
        )
        return DesktopState(
            mode=mode,
            profiles=AIProfiles(version=1, active=slot, profiles=profiles),
            keys=keys,
            operator_password=self.operator_password,
            csrf_secret=self.csrf_secret,
            ingress_secret=self.ingress_secret,
            whatsapp=self.whatsapp,
        )

    def configure_whatsapp(
        self, phone_id: str, app_secret: str, *, allow_public: bool
    ) -> "DesktopState":
        if not allow_public:
            raise ValueError(
                "WhatsApp webhook activation requires explicit confirmation."
            )
        phone_id = phone_id.strip()
        if not re.fullmatch(r"[0-9]{5,32}", phone_id):
            raise ValueError("Use the numeric Meta phone number ID.")
        previous = (
            self.whatsapp
            if self.whatsapp and self.whatsapp.phone_id == phone_id
            else None
        )
        if not app_secret and previous:
            app_secret = previous.app_secret
        token = (
            previous.verify_token
            if previous and previous.app_secret == app_secret
            else secrets.token_urlsafe(32)
        )
        return DesktopState.model_validate(
            self.model_dump()
            | {
                "whatsapp": DesktopWhatsApp(
                    phone_id=phone_id, app_secret=app_secret, verify_token=token
                )
            }
        )

    def disable_whatsapp(self, *, forget: bool = False) -> "DesktopState":
        whatsapp = (
            None
            if forget or self.whatsapp is None
            else self.whatsapp.model_copy(update={"enabled": False})
        )
        return DesktopState.model_validate(self.model_dump() | {"whatsapp": whatsapp})

    def settings(self, directory: Path, mapping: Path) -> Settings:
        demo = self.mode == "demo"
        whatsapp = (
            self.whatsapp
            if not demo and self.whatsapp and self.whatsapp.enabled
            else None
        )
        config = Settings(
            data=directory / ("demo" if demo else "connected"),
            config=mapping,
            demo=demo,
            auto_accept=False,
            admin_password=self.operator_password,
            csrf_secret=self.csrf_secret,
            json_sources="{}" if demo else '{"desktop":"MEP_DESKTOP_INGRESS_SECRET"}',
            meta_secret=whatsapp.app_secret if whatsapp else "",
            meta_verify=whatsapp.verify_token if whatsapp else "",
            whatsapp_sources=json.dumps(
                {f"desktop-wa-{whatsapp.phone_id}": whatsapp.phone_id}
                if whatsapp
                else {}
            ),
            debounce=1,
            max_wait=5,
            desktop_managed=True,
        )
        config = self.profiles.profiles[self.profiles.active].apply(config, self.keys)
        return replace(config, ai_profile_name=self.profiles.active)


Snapshot = TypeVar("Snapshot", bound=BaseModel)


class ProtectedStore(Generic[Snapshot]):
    """One encrypted snapshot; used by independent user-owned desktop settings."""

    def __init__(self, path: Path, cipher: Cipher, model: type[Snapshot]) -> None:
        self.path = path
        self.cipher = cipher
        self.model = model

    def load(self) -> Snapshot:
        try:
            with self.path.open("rb") as stream:
                raw = stream.read(LIMIT + 1)
        except FileNotFoundError:
            raise
        except OSError:
            raise ValueError("Could not read the desktop configuration.") from None
        try:
            if not raw or len(raw) > LIMIT:
                raise ValueError("Invalid encrypted configuration size.")
            return self.model.model_validate_json(self.cipher.unprotect(raw))
        except (OSError, ValueError, ValidationError):
            # Validation errors can contain submitted credential values.
            raise ValueError(
                "Could not decrypt or validate desktop configuration."
            ) from None

    def save(self, state: Snapshot) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary: Path | None = None
        try:
            data = self.cipher.protect(state.model_dump_json().encode("utf-8"))
            if not data or len(data) > LIMIT:
                raise ValueError("Invalid encrypted configuration size.")
            with tempfile.NamedTemporaryFile(
                dir=self.path.parent, mode="wb", delete=False
            ) as stream:
                temporary = Path(stream.name)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except (OSError, ValueError):
            raise ValueError(
                "Could not save encrypted desktop configuration."
            ) from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


class DesktopStore(ProtectedStore[DesktopState]):
    def __init__(self, path: Path, cipher: Cipher) -> None:
        super().__init__(path, cipher, DesktopState)

    def load_or_create(self) -> DesktopState:
        try:
            return self.load()
        except FileNotFoundError:
            state = DesktopState.initial()
            self.save(state)
            return state
