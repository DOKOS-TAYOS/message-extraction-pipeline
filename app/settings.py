"""Environment configuration; secrets never have production defaults."""

import os
import re
import warnings
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

from app.ai_profiles import load_profiles
from app.data_scope import validate_scoped_settings
from app.module_spec import select_module
from app.pipeline_config import load_pipeline_config, read_task_instructions
from app.sources import audio_source_names, source_configs


@dataclass(frozen=True)
class Settings:
    data: Path = Path("data")
    config: Path = Path("config/mapping.json")
    demo: bool = True
    auto_accept: bool = False
    admin_user: str = "admin"
    admin_password: str = field(default="", repr=False)
    csrf_secret: str = field(default="", repr=False)
    meta_secret: str = field(default="", repr=False)
    meta_verify: str = field(default="", repr=False)
    meta_phone_id: str = ""
    whatsapp_sources: str = "{}"
    whatsapp_audio_sources: str = "[]"
    meta_media_token: str = field(default="", repr=False)
    meta_graph_version: str = ""
    audio_python: str = ""
    audio_model_dir: str = ""
    audio_engine: str = "whisper"
    audio_allow_cloud: bool = False
    audio_api_model: str = ""
    audio_api_key: str = field(default="", repr=False)
    audio_language: str = "es"
    audio_preprocess: str = "raw"
    audio_secondary_engine: str = ""
    audio_secondary_model_dir: str = ""
    audio_secondary_policy: str = "always"
    audio_azure_resource: str = ""
    json_sources: str = "{}"
    output_format: str = "xlsx"
    ai_provider: str = "openai"
    ai_base_url: str = ""
    ai_api_key: str = field(default="", repr=False)
    api_key: str = field(default="", repr=False)
    model: str = "gpt-6-luna"
    fallback: str = ""
    extra_instructions: str = field(default="", repr=False)
    api_base: str = "https://api.openai.com/v1"
    debounce: int = 5
    max_wait: int = 60
    max_messages: int = 30
    max_chars: int = 18000
    max_output_tokens: int = 2000
    ai_timeout_seconds: int = 35
    ai_recovery_transient_seconds: int = 30
    ai_recovery_max_seconds: int = 900
    ai_recovery_action_seconds: int = 900
    max_attempts: int = 3
    worker_interval: float = 2.0
    timezone: str = "Europe/Madrid"
    site_api_token: str = field(default="", repr=False)
    site_api_allow_orders: bool = False
    auth_failures_per_minute: int = 30
    operator_requests_per_minute: int = 600
    ai_daily_call_limit: int = 0
    ai_monthly_call_limit: int = 0
    ai_daily_token_limit: int = 0
    ai_monthly_token_limit: int = 0
    text_retention_days: int = 0
    module: str = "orders"
    ai_profile_file: Path | None = None
    ai_profile_name: str = ""
    desktop_managed: bool = False
    data_scope: str = field(default="", repr=False)

    @classmethod
    def from_env(cls, *, allow_pilot: bool = False) -> "Settings":
        env_file = Path(os.environ.get("MEP_ENV_FILE", ".env"))
        if "MEP_ENV_FILE" in os.environ and not env_file.is_file():
            raise ValueError("Configured MEP_ENV_FILE does not exist.")
        if env_file.is_file():
            if os.name == "posix" and env_file.stat().st_mode & 0o077:
                warnings.warn(
                    "Private environment file has group/other permissions.",
                    RuntimeWarning,
                    stacklevel=2,
                )
            load_dotenv(env_file, override=False, interpolate=False)
        pipeline_file = Path(os.environ.get("MEP_PIPELINE_FILE", "pipeline.toml"))
        if "MEP_PIPELINE_FILE" in os.environ and not pipeline_file.is_file():
            raise ValueError("Configured MEP_PIPELINE_FILE does not exist.")
        # TOML is authoritative only for its explicitly listed non-secret fields.
        e = dict(os.environ)
        if pipeline_file.is_file():
            e.update(load_pipeline_config(pipeline_file))
        module = select_module(e.get("MEP_MODULE", "orders"), allow_pilot=allow_pilot)
        if module.identifier != "orders" and e.get("TASK_INSTRUCTIONS_FILE", ""):
            raise ValueError("Order instructions are not supported in module pilots.")
        for flag in (
            "DEMO_MODE",
            "AUTO_ACCEPT",
            "SITE_API_ALLOW_ORDERS",
            "AUDIO_ALLOW_CLOUD",
        ):
            if flag in e and e[flag] not in {"0", "1"}:
                raise ValueError(f"{flag} must be 0 or 1.")
        settings = cls(
            data=Path(e.get("DATA_DIR", "data")),
            config=Path(e.get("MAPPING_FILE", "config/mapping.json")),
            demo=e.get("DEMO_MODE", "1") == "1",
            auto_accept=e.get("AUTO_ACCEPT", "0") == "1",
            admin_user=e.get("ADMIN_USER", "admin"),
            admin_password=e.get("ADMIN_PASSWORD", ""),
            csrf_secret=e.get("CSRF_SECRET", ""),
            meta_secret=e.get("META_APP_SECRET", ""),
            meta_verify=e.get("META_VERIFY_TOKEN", ""),
            meta_phone_id=e.get("META_PHONE_ID", ""),
            whatsapp_sources=e.get("WHATSAPP_SOURCES", "{}"),
            whatsapp_audio_sources=e.get("WHATSAPP_AUDIO_SOURCES", "[]"),
            meta_media_token=e.get("META_MEDIA_ACCESS_TOKEN", ""),
            meta_graph_version=e.get("META_GRAPH_VERSION", ""),
            audio_python=e.get("AUDIO_PYTHON", ""),
            audio_model_dir=e.get("AUDIO_MODEL_DIR", ""),
            audio_engine=e.get("AUDIO_ENGINE", "whisper"),
            audio_allow_cloud=e.get("AUDIO_ALLOW_CLOUD", "0") == "1",
            audio_api_model=e.get("AUDIO_API_MODEL", ""),
            audio_api_key=e.get("AUDIO_API_KEY", ""),
            audio_language=e.get("AUDIO_LANGUAGE", "es"),
            audio_preprocess=e.get("AUDIO_PREPROCESS", "raw"),
            audio_secondary_engine=e.get("AUDIO_SECONDARY_ENGINE", ""),
            audio_secondary_model_dir=e.get("AUDIO_SECONDARY_MODEL_DIR", ""),
            audio_secondary_policy=e.get("AUDIO_SECONDARY_POLICY", "always"),
            audio_azure_resource=e.get("AUDIO_AZURE_RESOURCE", ""),
            json_sources=e.get("JSON_SOURCES", "{}"),
            output_format=e.get("OUTPUT_FORMAT", module.output_formats[0]),
            ai_provider=e.get("AI_PROVIDER", "openai"),
            ai_base_url=e.get("AI_BASE_URL", ""),
            ai_api_key=e.get("AI_API_KEY", ""),
            api_key=e.get("OPENAI_API_KEY", ""),
            model=e.get("AI_MODEL") or e.get("OPENAI_MODEL", "gpt-6-luna"),
            fallback=e.get("OPENAI_FALLBACK_MODEL", ""),
            extra_instructions=read_task_instructions(
                e.get("TASK_INSTRUCTIONS_FILE", "")
            ),
            ai_timeout_seconds=int(e.get("AI_TIMEOUT_SECONDS", "35")),
            ai_recovery_transient_seconds=int(
                e.get("AI_RECOVERY_TRANSIENT_SECONDS", "30")
            ),
            ai_recovery_max_seconds=int(e.get("AI_RECOVERY_MAX_SECONDS", "900")),
            ai_recovery_action_seconds=int(e.get("AI_RECOVERY_ACTION_SECONDS", "900")),
            api_base=e.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            debounce=int(e.get("DEBOUNCE_SECONDS", "5")),
            max_wait=int(e.get("MAX_WAIT_SECONDS", "60")),
            timezone=e.get("TIMEZONE", "Europe/Madrid"),
            site_api_token=e.get("SITE_API_TOKEN", ""),
            site_api_allow_orders=e.get("SITE_API_ALLOW_ORDERS", "0") == "1",
            auth_failures_per_minute=int(e.get("AUTH_FAILURES_PER_MINUTE", "30")),
            operator_requests_per_minute=int(
                e.get("OPERATOR_REQUESTS_PER_MINUTE", "600")
            ),
            ai_daily_call_limit=int(e.get("AI_DAILY_CALL_LIMIT", "0")),
            ai_monthly_call_limit=int(e.get("AI_MONTHLY_CALL_LIMIT", "0")),
            ai_daily_token_limit=int(e.get("AI_DAILY_TOKEN_LIMIT", "0")),
            ai_monthly_token_limit=int(e.get("AI_MONTHLY_TOKEN_LIMIT", "0")),
            text_retention_days=int(e.get("TEXT_RETENTION_DAYS", "0")),
            module=module.identifier,
        )
        if e.get("MEP_AI_PROFILES_FILE"):
            path = Path(e["MEP_AI_PROFILES_FILE"]).resolve()
            profiles, _ = load_profiles(path)
            return profiles.apply(settings, e, path)
        return settings

    def validate(self, *, custom_provider: bool = False) -> None:
        from zoneinfo import ZoneInfo

        module = select_module(self.module)
        validate_scoped_settings(self)
        ZoneInfo(self.timezone)
        recovery_intervals = (
            self.ai_recovery_transient_seconds,
            self.ai_recovery_max_seconds,
            self.ai_recovery_action_seconds,
        )
        if any(type(value) is not int for value in recovery_intervals) or not (
            5
            <= self.ai_recovery_transient_seconds
            <= self.ai_recovery_max_seconds
            <= 86400
            and 60 <= self.ai_recovery_action_seconds <= 86400
        ):
            raise ValueError("Invalid inference recovery intervals.")
        limits = (
            self.auth_failures_per_minute,
            self.operator_requests_per_minute,
            self.ai_daily_call_limit,
            self.ai_monthly_call_limit,
            self.ai_daily_token_limit,
            self.ai_monthly_token_limit,
            self.text_retention_days,
        )
        if any(type(value) is not int or value < 0 for value in limits):
            raise ValueError("Security limits must be nonnegative integers.")
        if (
            not self.admin_user
            or len(self.admin_password) < 16
            or len(self.csrf_secret) < 32
        ):
            raise ValueError(
                "Set ADMIN_PASSWORD (16+ characters) and CSRF_SECRET (32+ characters)."
            )
        if (
            not self.admin_user.isascii()
            or ":" in self.admin_user
            or any(ord(char) < 32 or ord(char) == 127 for char in self.admin_user)
        ):
            raise ValueError("ADMIN_USER must be ASCII without colons or controls.")
        if not self.admin_password.isascii() or any(
            ord(char) < 32 or ord(char) == 127 for char in self.admin_password
        ):
            raise ValueError("ADMIN_PASSWORD must be ASCII without controls.")
        if self.admin_password == self.csrf_secret:
            raise ValueError("Use independent ADMIN_PASSWORD and CSRF_SECRET.")
        if self.site_api_token and (
            len(self.site_api_token) < 32
            or not self.site_api_token.isascii()
            or any(c.isspace() for c in self.site_api_token)
            or self.site_api_token
            in {
                self.admin_password,
                self.csrf_secret,
                self.meta_secret,
                self.meta_verify,
                self.api_key,
                self.ai_api_key,
            }
        ):
            raise ValueError(
                "Set an independent SITE_API_TOKEN (32+ ASCII characters)."
            )
        if self.site_api_allow_orders and not self.site_api_token:
            raise ValueError("Order API requires SITE_API_TOKEN.")
        phones = source_configs(self.whatsapp_sources)
        bridges = source_configs(self.json_sources)
        if set(phones) & set(bridges) or "whatsapp" in phones or "whatsapp" in bridges:
            raise ValueError("Duplicate or reserved source name.")
        if (
            len(set(phones.values())) != len(phones)
            or self.meta_phone_id in phones.values()
        ):
            raise ValueError("Duplicate WhatsApp phone ID.")
        if any(len(os.environ.get(key, "")) < 32 for key in bridges.values()):
            raise ValueError(
                "Each JSON source requires an environment secret of 32+ characters."
            )
        if len(set(bridges.values())) != len(bridges) or len(
            {os.environ[key] for key in bridges.values()}
        ) != len(bridges):
            raise ValueError("Use an independent secret per JSON source.")
        if self.site_api_token and any(
            self.site_api_token == os.environ[key] for key in bridges.values()
        ):
            raise ValueError("Use an independent SITE_API_TOKEN.")
        credentials = [
            self.admin_password,
            self.csrf_secret,
            self.meta_secret,
            self.meta_verify,
            self.site_api_token,
            *(os.environ[key] for key in bridges.values()),
        ]
        configured = [secret for secret in credentials if secret]
        if len(configured) != len(set(configured)) or set(configured) & {
            self.api_key,
            self.ai_api_key,
        }:
            raise ValueError("Use independent authentication secrets.")
        if self.text_retention_days > 36500:
            raise ValueError("Text retention exceeds the supported range.")
        if self.output_format not in module.output_formats:
            raise ValueError("Unknown output format.")
        if not self.demo and not (self.meta_phone_id or phones or bridges):
            raise ValueError("Production requires at least one source.")
        if (
            not self.demo
            and (self.meta_phone_id or phones)
            and (not self.meta_secret or not self.meta_verify)
        ):
            raise ValueError(
                "WhatsApp requires Meta app secret and verification token."
            )
        self.validate_audio()
        if self.demo and self.auto_accept:
            raise ValueError("Demo mode cannot auto-accept.")
        if not custom_provider:
            self.validate_provider(require_key=not self.demo)
        if not 0 <= self.debounce <= self.max_wait <= 3600:
            raise ValueError("Invalid debounce/max wait settings.")

    def validate_audio(self) -> None:
        selected = audio_source_names(self.whatsapp_audio_sources)
        if not selected:
            return
        phones = source_configs(self.whatsapp_sources)
        if self.meta_phone_id:
            phones["whatsapp"] = self.meta_phone_id
        if self.demo or not selected <= phones.keys():
            raise ValueError(
                "Audio requires explicitly selected live WhatsApp sources."
            )
        if any(not re.fullmatch(r"[0-9]{1,32}", phones[name]) for name in selected):
            raise ValueError("Invalid WhatsApp phone ID for audio.")
        token = self.meta_media_token
        if (
            not token
            or not token.isascii()
            or any(not 33 <= ord(c) <= 126 for c in token)
            or token
            in {
                self.admin_password,
                self.csrf_secret,
                self.meta_secret,
                self.meta_verify,
                self.site_api_token,
                self.api_key,
                self.ai_api_key,
                *(
                    os.environ[key]
                    for key in source_configs(self.json_sources).values()
                ),
            }
        ):
            raise ValueError("Set an independent META_MEDIA_ACCESS_TOKEN.")
        if not re.fullmatch(r"v[0-9]{1,3}\.[0-9]{1,2}", self.meta_graph_version):
            raise ValueError(
                "Set META_GRAPH_VERSION to the supported Meta API version."
            )
        if self.audio_language not in {"es", "en", "auto"}:
            raise ValueError("AUDIO_LANGUAGE must be es, en or auto.")
        if self.audio_secondary_engine:
            if (
                self.audio_engine not in {"whisper", "parakeet", "cohere"}
                or self.audio_language != "es"
                or self.audio_secondary_policy not in {"always", "risk"}
            ):
                raise ValueError(
                    "Contrast requires a Spanish local primary and valid policy."
                )
            alternate = self.secondary_audio_settings()
            if (
                alternate.audio_engine == self.audio_engine
                and Path(alternate.audio_model_dir).resolve()
                == Path(self.audio_model_dir).resolve()
            ):
                raise ValueError("Select distinct local speech models for contrast.")
            alternate.validate_audio()
        if self.audio_engine in {"gemini", "azure_speech"}:
            if not self.audio_allow_cloud:
                raise ValueError("Remote audio requires AUDIO_ALLOW_CLOUD=1.")
            if self.audio_engine == "gemini" and not re.fullmatch(
                r"gemini-[a-z0-9][a-z0-9.-]{0,100}", self.audio_api_model
            ):
                raise ValueError("Set AUDIO_API_MODEL to a supported Gemini model ID.")
            if self.audio_engine == "azure_speech" and not re.fullmatch(
                r"[a-z0-9][a-z0-9-]{0,62}", self.audio_azure_resource
            ):
                raise ValueError(
                    "Set AUDIO_AZURE_RESOURCE to the Azure Speech resource name."
                )
            key = self.audio_api_key
            if (
                not key
                or not key.isascii()
                or any(not 33 <= ord(c) <= 126 for c in key)
                or key
                in {
                    token,
                    self.admin_password,
                    self.csrf_secret,
                    self.meta_secret,
                    self.meta_verify,
                    self.site_api_token,
                    self.api_key,
                    self.ai_api_key,
                    *(
                        os.environ[name]
                        for name in source_configs(self.json_sources).values()
                    ),
                }
            ):
                raise ValueError("Set an independent AUDIO_API_KEY.")
            if not self.ai_daily_call_limit or not self.ai_monthly_call_limit:
                raise ValueError("Remote audio requires daily and monthly call limits.")
            if self.audio_preprocess != "raw":
                raise ValueError("Remote audio requires AUDIO_PREPROCESS=raw.")
            python = Path(self.audio_python)
            if not python.is_absolute() or not python.is_file():
                raise ValueError(
                    "Run optional decoder setup and configure AUDIO_PYTHON."
                )
            return
        if self.audio_engine == "whisper":
            model_files = ("config.json", "model.bin", "tokenizer.json")
        elif self.audio_engine == "parakeet":
            model_files = (
                "encoder.int8.onnx",
                "decoder.int8.onnx",
                "joiner.int8.onnx",
                "tokens.txt",
            )
        elif self.audio_engine == "cohere":
            model_files = ("cohere-transcribe-2-nano-q8_0.gguf",)
            if self.audio_language != "es" or self.audio_preprocess != "raw":
                raise ValueError("Experimental Cohere requires es and raw audio.")
        else:
            raise ValueError("Unsupported AUDIO_ENGINE.")
        python = Path(self.audio_python)
        model = Path(self.audio_model_dir)
        if (
            not python.is_absolute()
            or not python.is_file()
            or not model.is_absolute()
            or not all((model / name).is_file() for name in model_files)
        ):
            raise ValueError("Run optional audio setup and configure absolute paths.")
        if self.audio_preprocess not in {"raw", "standard", "denoise", "dehum"}:
            raise ValueError(
                "AUDIO_PREPROCESS must be raw, standard, denoise or dehum."
            )

    def secondary_audio_settings(self) -> "Settings":
        """Use the trusted existing interpreter; prevent recursive contrast."""
        engine = self.audio_secondary_engine
        if engine not in {"whisper", "parakeet", "cohere", "gemini", "azure_speech"}:
            raise ValueError("Unsupported AUDIO_SECONDARY_ENGINE.")
        return replace(
            self,
            audio_engine=engine,
            audio_model_dir=self.audio_secondary_model_dir,
            audio_preprocess=(
                "raw" if engine in {"gemini", "azure_speech"} else self.audio_preprocess
            ),
            audio_secondary_engine="",
        )

    def validate_provider(self, *, require_key: bool = True) -> None:
        if (
            type(self.ai_timeout_seconds) is not int
            or not 5 <= self.ai_timeout_seconds <= 600
        ):
            raise ValueError("AI_TIMEOUT_SECONDS must be between 5 and 600.")
        if self.ai_provider == "openai":
            if self.api_base not in {
                "https://api.openai.com/v1",
                "https://eu.api.openai.com/v1",
            }:
                raise ValueError("Use an approved OpenAI HTTPS endpoint.")
            if require_key and not self.api_key:
                raise ValueError("OpenAI credentials required.")
        elif self.ai_provider == "anthropic":
            if self.ai_base_url:
                raise ValueError("Anthropic uses its fixed HTTPS API endpoint.")
            if require_key and not self.ai_api_key:
                raise ValueError("AI provider credentials required.")
        elif self.ai_provider == "llama_cpp":
            url = urlsplit(self.ai_base_url)
            if (
                url.scheme != "http"
                or url.hostname not in {"127.0.0.1", "::1"}
                or url.username is not None
                or url.password is not None
                or url.query
                or url.fragment
                or url.path.rstrip("/") != "/v1"
                or not url.port
            ):
                raise ValueError("Use a loopback llama-server HTTP URL ending in /v1.")
        elif self.ai_provider == "azure_openai":
            if not re.fullmatch(
                r"https://[a-z0-9][a-z0-9-]{0,62}\.(?:openai|services\.ai)"
                r"\.azure\.com/openai/v1/?",
                self.ai_base_url,
            ):
                raise ValueError("Use an explicit Azure OpenAI or Foundry v1 endpoint.")
            if require_key and not self.ai_api_key:
                raise ValueError("Azure OpenAI credentials required.")
        elif self.ai_provider == "copilot_studio_gateway":
            # The operator selects one trusted HTTPS gateway, not an arbitrary
            # Microsoft endpoint or a credential-bearing URL.
            url = urlsplit(self.ai_base_url)
            if (
                not self.ai_base_url.isascii()
                or any(ord(char) <= 32 or ord(char) >= 127 for char in self.ai_base_url)
                or url.scheme != "https"
                or not url.hostname
                or url.username is not None
                or url.password is not None
                or "?" in self.ai_base_url
                or "#" in self.ai_base_url
                or url.path not in {"/v1", "/v1/"}
                or url.port == 0
            ):
                raise ValueError("Configure a trusted HTTPS Copilot gateway /v1 URL.")
            if require_key and (
                len(self.ai_api_key) < 32
                or not re.fullmatch(r"[A-Za-z0-9._~-]+", self.ai_api_key)
                or self.ai_api_key in {self.api_key, self.audio_api_key}
            ):
                raise ValueError("Use an independent Copilot gateway bearer secret.")
            if self.model != "copilot-studio" or self.fallback or self.auto_accept:
                raise ValueError("Copilot gateway requires one fixed agent and review.")
            if self.ai_daily_call_limit <= 0 or self.ai_monthly_call_limit <= 0:
                raise ValueError("Copilot gateway requires positive call limits.")
            if self.ai_daily_token_limit or self.ai_monthly_token_limit:
                raise ValueError("Copilot gateway does not guarantee token accounting.")
        elif self.ai_provider == "chat_completions":
            url = urlsplit(self.ai_base_url)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username
                or url.password
                or url.query
                or url.fragment
            ):
                raise ValueError("Configure an explicit HTTPS API base URL.")
            if require_key and not self.ai_api_key:
                raise ValueError("AI provider credentials required.")
        else:
            raise ValueError("Unknown AI provider.")
