"""Read the business catalog and fill a bounded, preformatted XLSX template."""

import json
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils.cell import column_index_from_string

from app.domain import Catalog, Order, Product
from app.sources import identity

FIELDS = {
    "order_id",
    "customer",
    "sku",
    "product",
    "quantity",
    "unit",
    "delivery_date",
    "status",
    "source",
}


def read_mapping(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def read_catalog(path: Path, mapping: dict) -> Catalog:
    m = mapping["catalog"]
    columns = m["columns"]
    indices = [column_index_from_string(col) for col in columns.values()]
    if (
        not {"sku", "name", "unit"}.issubset(columns)
        or not set(columns) <= {"sku", "name", "unit", "aliases"}
        or len(set(indices)) != len(indices)
        or any(i > 16384 for i in indices)
        or type(m["first_row"]) is not int
        or not 1 <= m["first_row"] <= 1048576
    ):
        raise ValueError("Invalid catalog mapping")
    wb = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        ws = wb[m["sheet"]]
        products = []
        for row in ws.iter_rows(min_row=m["first_row"], values_only=True):

            def get(key: str, row: tuple[Any, ...]) -> Any:
                col = m["columns"].get(key)
                idx = column_index_from_string(col) - 1 if col else len(row)
                return row[idx] if idx < len(row) else None

            sku, name, unit, aliases = (
                get(k, row) for k in ("sku", "name", "unit", "aliases")
            )
            if all(v is None for v in (sku, name, unit, aliases)):
                continue
            if (
                not isinstance(sku, str)
                or not isinstance(name, str)
                or not isinstance(unit, str)
            ):
                raise ValueError(
                    "SKU, name and unit must be text (preserve leading zeroes)."
                )
            products.append(
                Product(
                    sku=sku.strip(),
                    name=name.strip(),
                    unit=unit.strip(),
                    aliases=[
                        a.strip() for a in str(aliases or "").split("|") if a.strip()
                    ],
                )
            )
        limits = mapping.get("review_limits", {})
        if not isinstance(limits, dict):
            raise ValueError("review_limits must be an object keyed by SKU")
        return Catalog(products, review_limits=limits)
    finally:
        wb.close()


def export_xlsx(
    path: Path, mapping: dict, orders: list[dict], catalog: Catalog
) -> bytes:
    m = mapping["export"]
    columns = m["columns"]
    start = m["first_row"]
    end = m["last_row"]
    indices = [column_index_from_string(col) for col in columns.values()]
    if (
        not {"order_id", "customer", "sku", "quantity"}.issubset(columns)
        or not set(columns) <= FIELDS
        or len(set(indices)) != len(columns)
        or any(i > 16384 for i in indices)
        or type(start) is not int
        or type(end) is not int
        or not 1 <= start <= end <= 100000
    ):
        raise ValueError("Invalid template mapping")
    rows = []
    for rec in orders:
        source, sender = identity(rec["customer"])
        order = Order.model_validate_json(rec["snapshot"])
        for line in order.lines:
            rows.append(
                {
                    "order_id": str(rec["id"]),
                    "customer": sender,
                    "source": source,
                    "sku": line.sku,
                    "product": catalog.products[line.sku].name,
                    "quantity": float(Decimal(line.quantity)),
                    "unit": line.unit,
                    "delivery_date": date.fromisoformat(order.delivery_date)
                    if order.delivery_date
                    else None,
                    "status": rec["status"],
                }
            )
    if len(rows) > end - start + 1:
        raise ValueError(
            "Template capacity exceeded; change date filter or enlarge reserved area."
        )
    wb = load_workbook(path, keep_links=False)
    try:
        ws = wb[m["sheet"]]
        for r in range(start, end + 1):
            for col in columns.values():
                cell = ws.cell(r, column_index_from_string(col))
                if (
                    isinstance(cell, MergedCell)
                    or cell.data_type == "f"
                    or cell.value is not None
                ):
                    raise ValueError(
                        f"Template input cell must be empty: {cell.coordinate}"
                    )
        for r, values in enumerate(rows, start):
            for field, col in columns.items():
                cell = ws.cell(r, column_index_from_string(col))
                value = values[field]
                cell.value = value
                if isinstance(value, str):
                    cell.data_type = (
                        "s"  # Prevent formula injection, including leading '='.
                    )
        output = BytesIO()
        wb.save(output)
        return output.getvalue()
    finally:
        wb.close()
