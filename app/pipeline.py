"""Provider- and domain-independent inference boundary.

Only a trusted local processor receives the transient pseudonym mapping.
"""
from dataclasses import replace
from typing import Callable, TypeVar

from pydantic import BaseModel

from app.privacy import Masking
from app.providers import Provider, StructuredRequest

T = TypeVar('T')


def run_pipeline(provider: Provider, model: str, request: StructuredRequest,
                 process: Callable[[BaseModel, Masking], T],
                 identifiers: tuple[str, ...] = ()) -> tuple[T, dict]:
    masking = Masking()
    protected = replace(request, instructions=masking.mask(request.instructions, identifiers),
                        data=masking.mask_tree(request.data, identifiers))
    result, usage = provider.generate(model, protected)
    # Enforce the task's schema even when the provider is a custom adapter.
    validated = request.schema.model_validate(result.model_dump())
    return process(validated, masking), usage
