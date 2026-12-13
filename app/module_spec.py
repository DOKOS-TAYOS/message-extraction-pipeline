"""Static installation contract; no imports or discovery from configuration."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModuleSpec:
    identifier: str
    database_filename: str
    output_formats: tuple[str, ...]
    database_application_id: int


ORDERS = ModuleSpec("orders", "orders.sqlite3", ("xlsx", "json"), 0x4D45504F)


def select_module(identifier: str) -> ModuleSpec:
    """Reject unimplemented modules before opening any business files."""
    if identifier != ORDERS.identifier:
        raise ValueError("Unsupported module. Only orders is currently available.")
    return ORDERS
