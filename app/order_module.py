"""Composition of the only implemented business module: orders."""

from app.domain import Catalog
from app.excel import read_catalog, read_mapping
from app.module_spec import select_module
from app.outputs import ExcelOutput, JsonOutput, Output
from app.settings import Settings
from app.store import Store
from app.worker import run_worker as run_worker


def load_catalog_and_output(
    settings: Settings, output: Output | None = None
) -> tuple[Catalog, Output]:
    """Validate business files without opening or migrating the live database."""
    select_module(settings.module)
    mapping = read_mapping(settings.config)
    catalog = read_catalog(settings.data / "catalog.xlsx", mapping)
    output = output or (
        ExcelOutput(settings.data / "template.xlsx", mapping, catalog)
        if settings.output_format == "xlsx"
        else JsonOutput()
    )
    output.render([])
    return catalog, output


def open_order_store(settings: Settings) -> Store:
    module = select_module(settings.module)
    return Store(
        settings.data / module.database_filename, data_scope=settings.data_scope
    )
