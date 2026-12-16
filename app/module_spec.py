"""Static installation contract; no imports or discovery from configuration."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModuleSpec:
    identifier: str
    database_filename: str
    output_formats: tuple[str, ...]
    database_application_id: int


ORDERS = ModuleSpec("orders", "orders.sqlite3", ("xlsx", "json"), 0x4D45504F)
TIME_TRACKING = ModuleSpec(
    "time_tracking", "time_tracking.sqlite3", ("csv",), 0x4D455054
)
WORK_REPORTS = ModuleSpec(
    "work_reports", "work_reports.sqlite3", ("json", "text"), 0x4D455052
)


def select_module(identifier: str, *, allow_pilot: bool = False) -> ModuleSpec:
    """Only explicit supervised entry points may select unfinished modules."""
    if identifier == ORDERS.identifier:
        return ORDERS
    if allow_pilot:
        for module in (TIME_TRACKING, WORK_REPORTS):
            if identifier == module.identifier:
                return module
    raise ValueError("Unsupported module. Only orders is available in the service.")
