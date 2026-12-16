"""Compatibility exports for the integrated time reference scope."""

from typing import Any

from app import time_reference_scope as _implementation


def __getattr__(name: str) -> Any:
    """Keep campaign and replay imports pointed at the application module."""
    return getattr(_implementation, name)
