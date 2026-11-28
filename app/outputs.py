"""Order export adapters; no knowledge of HTTP, authentication or storage."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.domain import Catalog, Order
from app.excel import export_xlsx
from app.sources import identity


class Output(Protocol):
    filename: str
    media_type: str

    def render(self, rows: list[dict]) -> bytes: ...


@dataclass
class ExcelOutput:
    template: Path
    mapping: dict
    catalog: Catalog
    filename: str = "pedidos.xlsx"
    media_type: str = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

    def render(self, rows: list[dict]) -> bytes:
        return export_xlsx(self.template, self.mapping, rows, self.catalog)


@dataclass
class JsonOutput:
    filename: str = "pedidos.json"
    media_type: str = "application/json"

    def render(self, rows: list[dict]) -> bytes:
        records = []
        for row in rows:
            source, sender = identity(row["customer"])
            records.append(
                {
                    "order_id": row["id"],
                    "source": source,
                    "customer": sender,
                    "status": row["status"],
                    **Order.model_validate_json(row["snapshot"]).model_dump(),
                }
            )
        return json.dumps(records, ensure_ascii=False, indent=2).encode("utf-8")
