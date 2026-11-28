"""Provider- and domain-independent inference boundary.

Only a trusted local processor receives the transient pseudonym mapping.
"""

import time
from collections import Counter
from dataclasses import replace
from typing import Callable, TypeVar

from pydantic import BaseModel

from app.privacy import Masking
from app.providers import Provider, StructuredRequest

T = TypeVar("T")


def run_pipeline(
    provider: Provider,
    model: str,
    request: StructuredRequest,
    process: Callable[[BaseModel, Masking], T],
    identifiers: tuple[str, ...] = (),
    *,
    observer: Callable[[str, dict], None] | None = None,
) -> tuple[T, dict]:
    started = time.monotonic()
    masking = Masking()
    protected = replace(
        request,
        instructions=masking.mask(request.instructions, identifiers),
        data=masking.mask_tree(request.data, identifiers),
    )
    if observer:
        kinds = Counter(token.split("_", 2)[1] for token in masking.values)
        observer(
            "masked",
            {
                "unique_pseudonyms": len(masking.values),
                "kinds": dict(kinds),
                "milliseconds": round((time.monotonic() - started) * 1000, 2),
            },
        )
        observer("model_started", {})
    started = time.monotonic()
    result, usage = provider.generate(model, protected)
    if observer:
        observer(
            "model_returned",
            {
                "seconds": round(time.monotonic() - started, 3),
                "input_tokens": int(usage.get("input_tokens", 0)),
                "output_tokens": int(usage.get("output_tokens", 0)),
            },
        )
    # Enforce the task's schema even when the provider is a custom adapter.
    validated = request.schema.model_validate(result.model_dump())
    if observer:
        observer("schema_checked", {})
    output = process(validated, masking)
    if observer:
        observer("locally_processed", {})
    return output, usage
