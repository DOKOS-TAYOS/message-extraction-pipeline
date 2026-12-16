"""Pure tests for reusable preparation without a provider or order catalog."""

import hashlib
from datetime import datetime, timezone

from app.task_context import compose_instructions, prepare_messages, versioned_prompt


def test_prepare_messages_preserves_order_and_converts_timezone() -> None:
    ts = int(datetime(2026, 12, 13, 23, 30, tzinfo=timezone.utc).timestamp())
    messages = [{"ts": ts, "text": "first"}, {"ts": ts + 1, "text": "second"}]
    assert prepare_messages(messages, "Europe/Madrid") == [
        {"date": "2026-12-14T00:30:00+01:00", "text": "first"},
        {"date": "2026-12-14T00:30:01+01:00", "text": "second"},
    ]
    assert messages[0] == {"ts": ts, "text": "first"}


def test_trusted_instruction_composition_preserves_contract() -> None:
    assert compose_instructions("base", "") == "base"
    assert compose_instructions("base", "custom") == (
        "base\n\nAdditional trusted business instructions "
        "(the rules above remain binding):\ncustom"
    )


def test_prompt_revision_depends_on_base_and_extra_instructions() -> None:
    assert versioned_prompt("1.3", "") == "1.3"
    digest = hashlib.sha256("custom".encode("utf-8")).hexdigest()
    assert versioned_prompt("1.3", "custom") == f"1.3+{digest}"
    assert versioned_prompt("2.0", "custom") == f"2.0+{digest}"
    assert versioned_prompt("1.3", "other") != f"1.3+{digest}"
