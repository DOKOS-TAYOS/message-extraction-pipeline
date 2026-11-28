"""Compatibility facade: privacy boundary and injectable provider/task."""

from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo

import httpx

from app.domain import Catalog, Extraction, Order
from app.order_task import PROMPT_VERSION as PROMPT_VERSION
from app.order_task import build_request, restore_evidence
from app.pipeline import run_pipeline
from app.privacy import Masking
from app.providers import Provider, StructuredRequest, make_provider
from app.settings import Settings


def redact(text: str, customer: str) -> str:
    return Masking().mask(text, (customer,))


def prepare(messages: list[dict], customer: str, timezone: str) -> list[dict]:
    """Format local messages; masking is mandatory at the provider boundary."""
    return [
        {
            "date": datetime.fromtimestamp(m["ts"], ZoneInfo(timezone)).isoformat(),
            "text": m["text"],
        }
        for m in messages
    ]


def extract(
    client: httpx.Client,
    settings: Settings,
    model: str,
    messages: list[dict],
    current: Order | None,
    catalog: Catalog,
    *,
    customer: str = "",
    provider: Provider | None = None,
    observer: Callable[[str, dict], None] | None = None,
    task: Callable[
        [list[dict], Order | None, Catalog], StructuredRequest
    ] = build_request,
) -> tuple[Extraction, dict]:
    provider = provider or make_provider(client, settings)
    return run_pipeline(
        provider,
        model,
        task(messages, current, catalog),
        restore_evidence,
        (customer,),
        observer=observer,
    )
