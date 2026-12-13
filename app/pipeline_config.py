"""Optional non-secret configuration; legacy dotenv-only installs still work."""

import json
import tomllib
from pathlib import Path

# A deliberately small allowlist. No module paths, commands or secrets are
# loaded from TOML. JSON source values name secrets in the environment.
FIELDS: dict[str, dict[str, tuple[str, type]]] = {
    "inputs": {
        "whatsapp_phone_id": ("META_PHONE_ID", str),
        "whatsapp": ("WHATSAPP_SOURCES", dict),
        "json": ("JSON_SOURCES", dict),
    },
    "output": {"format": ("OUTPUT_FORMAT", str)},
    "task": {
        "module": ("MEP_MODULE", str),
        "instructions_file": ("TASK_INSTRUCTIONS_FILE", str),
    },
    "ai": {
        "provider": ("AI_PROVIDER", str),
        "model": ("AI_MODEL", str),
        "base_url": ("AI_BASE_URL", str),
        "openai_base_url": ("OPENAI_BASE_URL", str),
        "fallback_model": ("OPENAI_FALLBACK_MODEL", str),
        "timeout_seconds": ("AI_TIMEOUT_SECONDS", int),
        "recovery_transient_seconds": ("AI_RECOVERY_TRANSIENT_SECONDS", int),
        "recovery_max_seconds": ("AI_RECOVERY_MAX_SECONDS", int),
        "recovery_action_seconds": ("AI_RECOVERY_ACTION_SECONDS", int),
    },
    "processing": {
        "debounce_seconds": ("DEBOUNCE_SECONDS", int),
        "max_wait_seconds": ("MAX_WAIT_SECONDS", int),
        "auto_accept": ("AUTO_ACCEPT", bool),
        "timezone": ("TIMEZONE", str),
    },
}


def load_pipeline_config(path: Path) -> dict[str, str]:
    """Translate a validated TOML file into existing settings keys."""
    with path.open("rb") as stream:
        document = tomllib.load(stream)
    result: dict[str, str] = {}
    for section, values in document.items():
        fields = FIELDS.get(section)
        if fields is None or not isinstance(values, dict):
            raise ValueError(f"Unknown or invalid pipeline section: {section}")
        for key, value in values.items():
            field = fields.get(key)
            if field is None:
                raise ValueError(f"Unknown pipeline setting: {section}.{key}")
            env_key, expected = field
            if type(value) is not expected:
                raise ValueError(f"Invalid type for pipeline setting: {section}.{key}")
            if expected is dict:
                if any(type(v) is not str for v in value.values()):
                    raise ValueError(f"Expected string values in {section}.{key}")
                result[env_key] = json.dumps(value, ensure_ascii=False)
            elif expected is bool:
                result[env_key] = "1" if value else "0"
            else:
                result[env_key] = str(value)
    return result


def read_task_instructions(filename: str) -> str:
    """Load optional trusted business instructions once, not for each message."""
    if not filename:
        return ""
    with Path(filename).open(encoding="utf-8") as stream:
        text = stream.read(16_001)
    if len(text) > 16_000 or not text.strip():
        raise ValueError("Task instructions must contain 1–16000 characters.")
    return text.strip()
