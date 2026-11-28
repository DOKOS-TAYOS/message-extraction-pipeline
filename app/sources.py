"""Normalize authenticated sources to the existing durable inbox contract."""

import json
import re
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.meta import parse_messages

_PREFIX = "source:"


def scoped(source: str, value: str) -> str:
    return _PREFIX + json.dumps(
        [source, value], ensure_ascii=False, separators=(",", ":")
    )


def identity(value: str) -> tuple[str, str]:
    if value.startswith(_PREFIX):
        source, sender = json.loads(value[len(_PREFIX) :])
        return source, sender
    return "whatsapp", value  # Preserve legacy single-source database identities.


def sender_of(value: str) -> str:
    return identity(value)[1]


class Incoming(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: str = Field(min_length=1, max_length=512)
    sender: str = Field(min_length=1, max_length=512)
    text: str = Field(min_length=1, max_length=100_000)
    timestamp: int = Field(ge=0, le=4_102_444_800)

    @field_validator("id", "sender")
    @classmethod
    def safe_identifier(cls, value: str) -> str:
        if not value.strip() or any(
            ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in value
        ):
            raise ValueError("Invalid message or sender identifier")
        return value

    @field_validator("text")
    @classmethod
    def valid_text(cls, value: str) -> str:
        # SQLite cannot store lone UTF-16 surrogates received in escaped JSON.
        value.encode("utf-8")
        return value


class Source(Protocol):
    def messages(self, payload: dict) -> list[tuple[str, str, str, int]]: ...


@dataclass(frozen=True)
class WhatsAppSource:
    name: str
    phone_id: str
    legacy: bool = False

    def messages(self, payload: dict) -> list[tuple[str, str, str, int]]:
        result = []
        for mid, sender, text, ts in parse_messages(payload, self.phone_id):
            item = Incoming(id=mid, sender=sender, text=text, timestamp=ts)
            if self.legacy and (
                item.id.startswith(_PREFIX) or item.sender.startswith(_PREFIX)
            ):
                raise ValueError("Reserved source namespace")
            result.append(
                (
                    item.id if self.legacy else scoped(self.name, item.id),
                    item.sender if self.legacy else scoped(self.name, item.sender),
                    item.text,
                    item.timestamp,
                )
            )
        return result


@dataclass(frozen=True)
class JsonSource:
    """Bridge contract for mail or other trusted, authenticated integrations."""

    name: str

    def messages(self, payload: dict) -> list[tuple[str, str, str, int]]:
        if (
            set(payload) != {"messages"}
            or not isinstance(payload["messages"], list)
            or len(payload["messages"]) > 100
        ):
            raise ValueError("Invalid message envelope")
        items = [Incoming.model_validate(item) for item in payload["messages"]]
        return [
            (scoped(self.name, i.id), scoped(self.name, i.sender), i.text, i.timestamp)
            for i in items
        ]


def source_configs(raw: str) -> dict[str, str]:
    """Map configured source names to phone IDs or environment secret names."""

    def unique_pairs(pairs: list[tuple[str, str]]) -> dict[str, str]:
        result: dict[str, str] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate source name")
            result[key] = value
        return result

    data = json.loads(raw, object_pairs_hook=unique_pairs)
    if not isinstance(data, dict) or any(
        not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", k) or not isinstance(v, str) or not v
        for k, v in data.items()
    ):
        raise ValueError("Invalid source configuration")
    return data
