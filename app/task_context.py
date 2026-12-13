"""Domain-independent message and prompt preparation."""

import hashlib
from datetime import datetime
from zoneinfo import ZoneInfo


def prepare_messages(messages: list[dict], timezone: str) -> list[dict]:
    """Format local messages before the mandatory inference privacy boundary."""
    return [
        {
            "date": datetime.fromtimestamp(m["ts"], ZoneInfo(timezone)).isoformat(),
            "text": m["text"],
        }
        for m in messages
    ]


def versioned_prompt(version: str, extra_instructions: str) -> str:
    """Identify the exact trusted instruction revision without logging its text."""
    if not extra_instructions:
        return version
    digest = hashlib.sha256(extra_instructions.encode("utf-8")).hexdigest()
    return f"{version}+{digest}"


def compose_instructions(instructions: str, extra_instructions: str) -> str:
    """Append trusted business instructions without weakening the base rules."""
    if not extra_instructions:
        return instructions
    return (
        instructions
        + "\n\nAdditional trusted business instructions (the rules above remain binding):\n"
        + extra_instructions
    )
