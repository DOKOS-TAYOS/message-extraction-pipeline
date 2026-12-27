"""Generate synthetic XLSX fixtures and start a local, offline demo."""

import getpass
import secrets
import sys
import warnings
from pathlib import Path

import uvicorn
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from app.main import create_app
from app.settings import Settings

DEMO_PRODUCTS: list[tuple[str, str, str, str]] = [
    ("P001", "Tomate pera", "kg", "tomate perita|tomate pera"),
    ("P002", "Patata", "kg", "patatas|papas"),
    ("P003", "Leche entera", "caja", "leche normal|entera"),
    ("P004", "Leche de avena", "caja", "bebida avena|avena"),
    ("P005", "Cebolla", "kg", "cebollas|cebolla seca"),
    ("P006", "Zanahoria", "kg", "zanahorias"),
    ("P007", "Pimiento rojo", "kg", "pimientos rojos|pimiento colorado"),
    ("P008", "Pimiento verde", "kg", "pimientos verdes"),
    ("P009", "Calabacín", "kg", "calabacines|zucchini"),
    ("P010", "Pepino", "kg", "pepinos"),
    ("P011", "Lechuga romana", "unidad", "lechugas|lechuga"),
    ("P012", "Ajo", "kg", "ajos|cabezas de ajo"),
    ("P013", "Limón", "kg", "limones"),
    ("P014", "Naranja", "kg", "naranjas"),
    ("P015", "Manzana Golden", "kg", "manzanas golden|manzana amarilla"),
    ("P016", "Plátano", "kg", "plátanos|banana|bananas"),
    ("P017", "Fresa", "kg", "fresas|frutilla"),
    ("P018", "Aguacate", "kg", "aguacates|palta"),
    ("P019", "Uva blanca", "kg", "uvas blancas|uva"),
    ("P020", "Pera conferencia", "kg", "peras conferencia|pera"),
    ("P021", "Huevos camperos", "docena", "huevos|docenas de huevos"),
    ("P022", "Yogur natural", "pack", "yogures naturales|yogur"),
    ("P023", "Queso manchego", "kg", "queso curado|manchego"),
    ("P024", "Mantequilla", "kg", "mantequilla sin sal"),
    ("P025", "Nata para cocinar", "litro", "nata|crema de leche"),
    ("P026", "Pechuga de pollo", "kg", "pollo|pechugas de pollo"),
    ("P027", "Carne picada de ternera", "kg", "carne picada|picada de ternera"),
    ("P028", "Lomo de cerdo", "kg", "lomo|lomo de cerdo"),
    ("P029", "Salmón", "kg", "salmón fresco|filete de salmón"),
    ("P030", "Merluza", "kg", "merluza fresca|filetes de merluza"),
    ("P031", "Arroz", "kg", "arroz redondo|arroz blanco"),
    ("P032", "Lentejas", "kg", "lenteja|lentejas pardinas"),
    ("P033", "Garbanzos", "kg", "garbanzo|garbanzos secos"),
    ("P034", "Pasta", "kg", "macarrones|espaguetis"),
    ("P035", "Harina de trigo", "kg", "harina|harina normal"),
    ("P036", "Azúcar", "kg", "azúcar blanco|azucar"),
    ("P037", "Aceite de oliva", "litro", "aceite|aceite oliva"),
    ("P038", "Tomate triturado", "lata", "tomate en lata|tomate triturado"),
    ("P039", "Atún en conserva", "pack", "latas de atún|atún"),
    ("P040", "Agua mineral", "caja", "agua|botellas de agua"),
    ("P041", "Zumo de naranja", "litro", "zumo naranja|jugo de naranja"),
    ("P042", "Café molido", "kg", "café|cafe molido"),
    ("P043", "Pan de molde", "paquete", "pan molde|pan para sándwich"),
    ("P044", "Miel", "kg", "miel natural"),
]


def create_examples(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    catalog = folder / "catalog.xlsx"
    template = folder / "template.xlsx"
    if not catalog.exists():
        wb = Workbook()
        ws = wb.active
        ws.title = "Catalogo"
        ws.append(["SKU", "Producto", "Unidad", "Alias (separados por |)"])
        for product in DEMO_PRODUCTS:
            ws.append(product)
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
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise SystemExit("The demo requires a private interactive terminal.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass(
                "Choose a unique temporary demo password (16+ ASCII characters): "
            )
    except (getpass.GetPassWarning, EOFError):
        raise SystemExit("Cannot read the demo password without echo.") from None
    if len(password) < 16 or not password.isascii() or not password.isprintable():
        raise SystemExit("The demo password must be 16+ printable ASCII characters.")
    folder = Path("demo-data")
    create_examples(folder)
    settings = Settings(
        data=folder,
        admin_password=password,
        csrf_secret=secrets.token_hex(32),
        debounce=1,
        max_wait=5,
    )
    app = create_app(settings)
    print("Open http://127.0.0.1:8000 — user: admin", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False)


if __name__ == "__main__":
    main()
