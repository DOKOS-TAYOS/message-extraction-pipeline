"""Generate synthetic XLSX fixtures and start a local, offline demo."""

import secrets
from pathlib import Path

import uvicorn
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from app.main import create_app
from app.settings import Settings


def create_examples(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    catalog = folder / "catalog.xlsx"
    template = folder / "template.xlsx"
    if not catalog.exists():
        wb = Workbook()
        ws = wb.active
        ws.title = "Catalogo"
        ws.append(["SKU", "Producto", "Unidad", "Alias (separados por |)"])
        ws.append(["P001", "Tomate pera", "kg", "tomate perita|tomate pera"])
        ws.append(["P002", "Patata", "kg", "patatas|papas"])
        ws.append(["P003", "Leche entera", "caja", "leche normal|entera"])
        ws.append(["P004", "Leche de avena", "caja", "bebida avena|avena"])
        wb.save(catalog)
        wb.close()
    if not template.exists():
        wb = Workbook()
        ws = wb.active
        ws.title = "Pedidos"
        ws.append(
            [
                "Pedido",
                "Cliente",
                "SKU",
                "Producto",
                "Cantidad",
                "Unidad",
                "Entrega",
                "Estado",
            ]
        )
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="174C75")
        for col, width in zip("ABCDEFGH", [12, 22, 14, 32, 14, 14, 16, 16]):
            ws.column_dimensions[col].width = width
        for row in range(2, 502):
            ws.cell(row, 7).number_format = "dd/mm/yyyy"
        ws.freeze_panes = "A2"
        wb.save(template)
        wb.close()


def main() -> None:
    folder = Path("demo-data")
    create_examples(folder)
    password = secrets.token_urlsafe(20)
    settings = Settings(
        data=folder,
        admin_password=password,
        csrf_secret=secrets.token_hex(32),
        debounce=1,
        max_wait=5,
    )
    print(
        f"Open http://127.0.0.1:8000 — user: admin — password: {password}", flush=True
    )
    uvicorn.run(create_app(settings), host="127.0.0.1", port=8000, access_log=False)


if __name__ == "__main__":
    main()
