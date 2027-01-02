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
from app.data_scope import scope_id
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


class DesktopBudget(BaseModel):
    """Existing durable limits, shared across desktop profiles and speech APIs."""

    model_config = ConfigDict(extra="forbid", strict=True)
    ai_daily_call_limit: int = Field(default=0, ge=0, le=2**31 - 1)
    ai_monthly_call_limit: int = Field(default=0, ge=0, le=2**31 - 1)
    ai_daily_token_limit: int = Field(default=0, ge=0, le=2**63 - 1)
    ai_monthly_token_limit: int = Field(default=0, ge=0, le=2**63 - 1)

    @property
    def call_limits_enabled(self) -> bool:
        return self.ai_daily_call_limit > 0 and self.ai_monthly_call_limit > 0


AudioEngine = Literal["whisper", "parakeet", "cohere", "gemini", "azure_speech"]


class DesktopAudio(BaseModel):
    """A trusted, externally provisioned speech runtime and separate credentials."""

    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = True
    engine: AudioEngine
    python: str = Field(min_length=1, max_length=4096)
    model_dir: str = Field(default="", max_length=4096)
    language: Literal["es", "en", "auto"] = "es"
    preprocess: Literal["raw", "standard", "denoise", "dehum"] = "raw"
    graph_version: str = Field(pattern=r"^v[0-9]{1,3}\.[0-9]{1,2}$")
    media_token: str = Field(min_length=1, max_length=8192, repr=False)
    api_model: str = Field(default="", max_length=200)
    azure_resource: str = Field(default="", max_length=63)
    api_key: str = Field(default="", max_length=8192, repr=False)

    @property
    def remote(self) -> bool:
        return self.engine in {"gemini", "azure_speech"}

    @model_validator(mode="after")
    def check_fields(self) -> "DesktopAudio":
        for secret in (self.media_token, self.api_key):
            if not secret.isascii() or any(not 33 <= ord(c) <= 126 for c in secret):
                raise ValueError("Invalid audio credential.")
        if self.remote:
            if (
                not self.api_key
                or self.api_key == self.media_token
                or self.model_dir
                or self.preprocess != "raw"
                or (
                    self.engine == "gemini"
                    and (not self.api_model or self.azure_resource)
                )
                or (
                    self.engine == "azure_speech"
                    and (not self.azure_resource or self.api_model)
                )
            ):
                raise ValueError("Invalid remote speech configuration.")
        elif (
            not self.model_dir or self.api_key or self.api_model or self.azure_resource
        ):
            raise ValueError("Invalid local speech configuration.")
        return self

    def apply(self, settings: Settings, source: str) -> Settings:
        return replace(
            settings,
            whatsapp_audio_sources=json.dumps([source]),
            meta_media_token=self.media_token,
            meta_graph_version=self.graph_version,
            audio_engine=self.engine,
            audio_python=self.python,
            audio_model_dir=self.model_dir,
            audio_language=self.language,
            audio_preprocess=self.preprocess,
            audio_allow_cloud=self.remote,
            audio_api_model=self.api_model,
            audio_azure_resource=self.azure_resource,
            audio_api_key=self.api_key,
        )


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
    budget: DesktopBudget = Field(default_factory=DesktopBudget)
    audio: DesktopAudio | None = None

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
        if self.audio:
            if not self.whatsapp or (self.audio.enabled and not self.whatsapp.enabled):
                raise ValueError("Audio requires the configured WhatsApp source.")
            other_secrets = {
                self.operator_password,
                self.csrf_secret,
                self.ingress_secret,
                self.whatsapp.app_secret,
                self.whatsapp.verify_token,
                *self.keys.values(),
            }
            if {self.audio.media_token, self.audio.api_key} & other_secrets:
                raise ValueError(
                    "Audio credentials must be independent of other credentials."
                )
            if (
                self.audio.enabled
                and self.audio.remote
                and not self.budget.call_limits_enabled
            ):
                raise ValueError(
                    "Cloud speech requires positive daily and monthly call limits."
                )
        return self

    def require_keyless_local(self) -> None:
        """Reject external credentials and non-local profiles for a restricted launcher."""
        if (
            self.profiles.active != "local"
            or set(self.profiles.profiles) != {"local"}
            or self.keys
            or self.whatsapp is not None
            or self.audio is not None
        ):
            raise ValueError("This launcher only accepts a keyless local profile.")
        profile = self.profiles.profiles["local"]
        if not profile.local or profile.key_env:
            raise ValueError("This launcher only accepts a keyless local profile.")
        # Also validate the endpoint for snapshots constructed in memory.
        profile.apply(Settings(), {})

    def require_connected_pilot(self) -> None:
        """Only local llama.cpp and OpenAI text profiles enter this variant."""
        if self.audio is not None:
            raise ValueError("Connected pilot does not support audio.")
        for profile in self.profiles.profiles.values():
            if (
                profile.provider not in {"llama_cpp", "openai"}
                or profile.fallback_model
            ):
                raise ValueError("Unsupported connected pilot profile.")
            profile.apply(Settings(), self.keys)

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
        # Preserve unrelated settings as the desktop snapshot grows.
        return DesktopState.model_validate(
            self.model_dump()
            | {
                "mode": mode,
                "profiles": AIProfiles(version=1, active=slot, profiles=profiles),
                "keys": keys,
            }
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
                ),
                # Never reuse a previous Meta media credential for another app/phone.
                "audio": self.audio
                if previous and previous.app_secret == app_secret
                else None,
            }
        )

    def disable_whatsapp(self, *, forget: bool = False) -> "DesktopState":
        whatsapp = (
            None
            if forget or self.whatsapp is None
            else self.whatsapp.model_copy(update={"enabled": False})
        )
        audio = (
            None
            if forget or self.audio is None
            else self.audio.model_copy(update={"enabled": False})
        )
        return DesktopState.model_validate(
            self.model_dump() | {"whatsapp": whatsapp, "audio": audio}
        )

    def configure_budget(self, budget: DesktopBudget) -> "DesktopState":
        return DesktopState.model_validate(self.model_dump() | {"budget": budget})

    def configure_audio(
        self,
        *,
        engine: AudioEngine,
        python: str,
        model_dir: str,
        language: Literal["es", "en", "auto"],
        preprocess: Literal["raw", "standard", "denoise", "dehum"],
        graph_version: str,
        media_token: str,
        api_model: str,
        azure_resource: str,
        api_key: str,
        allow_remote: bool,
    ) -> "DesktopState":
        if not self.whatsapp or not self.whatsapp.enabled:
            raise ValueError("Configure and enable the WhatsApp receiver first.")
        remote = engine in {"gemini", "azure_speech"}
        if remote and not allow_remote:
            raise ValueError("Remote speech requires explicit consent.")
        previous = self.audio
        if not media_token and previous:
            media_token = previous.media_token
        if (
            remote
            and not api_key
            and previous
            and (engine, api_model, azure_resource)
            == (previous.engine, previous.api_model, previous.azure_resource)
        ):
            api_key = previous.api_key
        audio = DesktopAudio(
            engine=engine,
            python=python,
            model_dir="" if remote else model_dir,
            language=language,
            preprocess=preprocess,
            graph_version=graph_version,
            media_token=media_token,
            api_model=api_model if engine == "gemini" else "",
            azure_resource=azure_resource if engine == "azure_speech" else "",
            api_key=api_key if remote else "",
        )
        candidate = DesktopState.model_validate(self.model_dump() | {"audio": audio})
        # Reuse the production validation without invoking the runtime or accessing
        # an environment secret. Loading a saved snapshot itself remains possible
        # if a user later moves the runtime and needs to repair its paths.
        source = f"desktop-wa-{self.whatsapp.phone_id}"
        speech_settings = audio.apply(
            Settings(
                demo=False,
                whatsapp_sources=json.dumps({source: self.whatsapp.phone_id}),
                **candidate.budget.model_dump(),
            ),
            source,
        )
        speech_settings.validate_audio()
        return candidate

    def disable_audio(self, *, forget: bool = False) -> "DesktopState":
        audio = (
            None
            if forget or self.audio is None
            else self.audio.model_copy(update={"enabled": False})
        )
        return DesktopState.model_validate(self.model_dump() | {"audio": audio})

    def settings(
        self, directory: Path, mapping: Path, *, connected_pilot: bool = False
    ) -> Settings:
        if connected_pilot:
            self.require_connected_pilot()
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
            **self.budget.model_dump(),
        )
        if whatsapp and self.audio and self.audio.enabled:
            config = self.audio.apply(config, f"desktop-wa-{whatsapp.phone_id}")
        config = self.profiles.profiles[self.profiles.active].apply(config, self.keys)
        config = replace(config, ai_profile_name=self.profiles.active)
        if connected_pilot and not demo:
            scope = scope_id(config)
            config = replace(config, data=config.data / scope, data_scope=scope)
        return config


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


class KeylessDesktopStore(DesktopStore):
    """Fail closed on incompatible snapshots; never silently migrate credentials."""

    def load(self) -> DesktopState:
        state = super().load()
        state.require_keyless_local()
        return state

    def save(self, state: DesktopState) -> None:
        state.require_keyless_local()
        super().save(state)


class ConnectedPilotDesktopStore(DesktopStore):
    """Keep the restricted text-only variant separate from ordinary desktop state."""

    def load(self) -> DesktopState:
        state = super().load()
        state.require_connected_pilot()
        return state

    def save(self, state: DesktopState) -> None:
        state.require_connected_pilot()
        super().save(state)
