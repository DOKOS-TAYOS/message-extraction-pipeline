"""Bounded lexical comparison of Spanish speech hypotheses; never rewrite."""

import re
from difflib import SequenceMatcher

CARDINALS = {
    word: value
    for value, word in enumerate(
        "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce "
        "trece catorce quince dieciséis diecisiete dieciocho diecinueve veinte "
        "veintiuno veintidós veintitrés veinticuatro veinticinco veintiséis "
        "veintisiete veintiocho veintinueve".split()
    )
}
# Accent omissions are common in ASR output; preserve numeric equivalence.
CARDINALS.update(
    {"dieciseis": 16, "veintidos": 22, "veintitres": 23, "veintiseis": 26}
)
TENS = {
    word: value
    for value, word in enumerate(
        "treinta cuarenta cincuenta sesenta setenta ochenta noventa".split(), 3
    )
}
UNITS = set(
    "hora horas minuto minutos segundo segundos kilo kilos kilogramo kilogramos "
    "gramo gramos litro litros mililitro mililitros caja cajas botella botellas "
    "unidad unidades pieza piezas paquete paquetes euro euros".split()
)
CRITICAL = UNITS | set(
    "no ni nunca sin tampoco perdón rectifico rectificación digo excepto salvo "
    "menos más coma medio media mitad cuarto - + % / : "
    "kg kgs g gr l ml cl h min s ud uds "
    "cien ciento doscientos doscientas trescientos trescientas "
    "cuatrocientos cuatrocientas quinientos quinientas seiscientos seiscientas "
    "setecientos setecientas ochocientos ochocientas novecientos novecientas "
    "mil millón millones corrige corrijo corrección anula cancelar cancela "
    "sustituye cambia".split()
)
# These cues trigger a second hypothesis even if the primary lost all numbers.
# They are not themselves a claim of critical semantic disagreement.
RISK_CONTEXT = set(
    "pedido pedidos pedir pido quiero queremos necesito necesitamos dame "
    "darnos trae tráeme traer traerme envia envía enviame envíame mandar "
    "manda entrega entregar entregas compra comprar añade anade agregar "
    "apunta apuntar anota anotar registra registrar registro registra "
    "trabajo trabajos tarea tareas jornada turno turnos reunión reunion "
    "reuniones desarrollo factura facturas importe precio precios "
    "cantidad cantidades total totales fecha fechas hoy mañana ayer "
    "lunes martes miércoles miercoles jueves viernes sábado sabado domingo "
    "dieciseis veintidos veintitres veintiseis".split()
)
MAX_TOKENS = 2000


def cardinal(words: list[str], start: int) -> tuple[str, int] | None:
    """Recognize a bounded Spanish cardinal, without guessing missing words."""
    if start >= len(words):
        return None
    word = words[start]
    if re.fullmatch(r"[0-9]{1,9}", word):
        return word, start + 1
    if word in CARDINALS:
        return str(CARDINALS[word]), start + 1
    if word in {"un", "una"} and start + 1 < len(words):
        if words[start + 1] in UNITS:
            return "1", start + 1
    if word in TENS:
        value = 10 * TENS[word]
        if start + 2 < len(words) and words[start + 1] == "y":
            last = CARDINALS.get(words[start + 2], 0)
            if 1 <= last <= 9:
                return str(value + last), start + 3
        return str(value), start + 1
    return None


def agreement_tokens(text: str) -> list[str]:
    """Diagnostic lexical equivalence only; original text remains untouched."""
    text = text.casefold().replace("−", "-").replace("⁄", "/")
    # Preserve fraction and clock-time separators without interpreting them.
    text = re.sub(r"(?<=[0-9])\s*([/:])\s*(?=[0-9])", r"\1", text)
    words = re.findall(
        r"[0-9]+(?:[,.][0-9]+)*|(?<=[0-9])[/:](?=[0-9])|[^\W\d_]+|[-+%]",
        text,
    )
    if not words or len(words) > MAX_TOKENS:
        raise ValueError("Invalid or oversized transcript for agreement analysis")
    output = []
    i = 0
    while i < len(words):
        number = cardinal(words, i)
        if number is not None:
            value, end = number
            if end < len(words) and words[end] == "coma":
                fraction = cardinal(words, end + 1)
                if fraction is not None and len(fraction[0]) <= 2:
                    # No inferred separator, regrouping of digits, or rounding.
                    value += "," + fraction[0]
                    end = fraction[1]
            output.append("#" + value)
            i = end
        else:
            word = words[i]
            output.append("#" + word if word[0].isdigit() else word)
            i += 1
    return output


def differences(primary: list[str], alternate: list[str]) -> list[dict]:
    spans = []
    matcher = SequenceMatcher(None, primary, alternate, autojunk=False)
    for tag, i, j, k, end in matcher.get_opcodes():
        if tag == "equal":
            continue
        left, right = primary[i:j], alternate[k:end]
        spans.append(
            {
                "primary_span": left,
                "alternate_span": right,
                "primary_token_range": [i, j],
                "critical_hint": any(
                    word.startswith("#") or word in CRITICAL for word in left + right
                ),
            }
        )
    return spans


def compare(primary: dict | None, alternate: dict | None) -> dict:
    """A disagreement or missing candidate never silently approves or rewrites."""
    if (
        primary is None
        or alternate is None
        or any(row["status"] != "ok" for row in (primary, alternate))
    ):
        return {"status": "unavailable", "differences": [], "requires_review": True}
    try:
        left = agreement_tokens(primary["hypothesis"])
        right = agreement_tokens(alternate["hypothesis"])
    except ValueError:
        return {"status": "unavailable", "differences": [], "requires_review": True}
    spans = differences(left, right)
    return {
        "status": "disagreement" if spans else "lexical_agreement",
        "critical_hint": any(span["critical_hint"] for span in spans),
        "differences": spans,
        "requires_review": True,
    }


def needs_contrast(text: str) -> bool:
    """Conservative escalation heuristic, not calibrated ASR confidence."""
    try:
        words = agreement_tokens(text)
    except ValueError:
        return True
    return (
        len(words) >= 30
        or "[inaudible]" in text.casefold()
        or any(
            word.startswith("#") or word in CRITICAL or word in RISK_CONTEXT
            for word in words
        )
    )
