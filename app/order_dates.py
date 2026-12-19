"""Conservative completion of an omitted delivery date in a reviewed order draft."""

import re
import unicodedata
from datetime import datetime, timedelta

_TOMORROW = re.compile(r"\bmanana\b")
_DELIVERY = re.compile(
    r"\bpara\s+manana\s*[:.!]?\s*$"
    r"|^manana\s+(?:me|nos)\s+"
    r"(?:traes|trae|entregas|entrega|mandas|manda|envias|envia|llevas|lleva)\b"
)
_UNCERTAIN = re.compile(
    r"\b(?:no|ni|nunca|si|quizas|quiza|igual|posiblemente|o|pasado|hoy|ayer|"
    r"lunes|martes|miercoles|jueves|viernes|sabado|domingo|antes|despues)\b"
    r"|\d{1,4}[-/]\d{1,2}|[?¿]"
)
_RELATIVE_CUE = re.compile(r"\bpasado\s+manana\b|\bmanana\b|\bhoy\b")
_OTHER_DATE = re.compile(
    r"\b(?:ayer|lunes|martes|miercoles|jueves|viernes|sabado|domingo)\b"
    r"|\b\d{1,2}[-/]\d{1,2}(?:[-/]\d{2,4})?\b"
    r"|\b(?:el\s+)?dia\s+\d{1,2}\b"
    r"|\b(?:el\s+)?\d{1,2}\s+de\s+"
    r"(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|"
    r"octubre|noviembre|diciembre)\b"
    r"|\b(?:el|para|entrega)\s+(?:dia\s+)?\d{1,2}\.\d{1,2}"
    r"(?:\.\d{2,4})?\b"
)
_EXPANDED_UNCERTAIN = re.compile(
    r"\b(?:no|ni|nunca|sin|si|cuando|mientras|siempre|caso|depende|sujeto|"
    r"quizas|quiza|igual|posiblemente|o|antes|despues|mejor|ahora|finalmente|"
    r"rectifico|corrijo|cambia|cambian|cambio|cambiamos|cambiar|pero|semana|"
    r"mes|proxima|proximo|siguiente|luego|en\s+vez|en\s+lugar)\b|[?¿]"
)
_EXPANDED_DELIVERY = re.compile(
    r"\bpara\s+(?:pasado\s+manana|manana|hoy)\b(?=$|[\s,:.!])"
    r"|^(?:pasado\s+manana|manana|hoy)\s+(?:me|nos)\s+"
    r"(?:traes|trae|entregas|entrega|mandas|manda|envias|envia|llevas|lleva)\b"
)


def fold(text: str) -> str:
    return " ".join(
        "".join(
            c
            for c in unicodedata.normalize("NFKD", text.casefold())
            if not unicodedata.combining(c)
        ).split()
    )


def tomorrow_date(messages: list[dict]) -> str | None:
    """Resolve only a single direct cue, using that message's local calendar day."""
    normalized = [fold(message["text"]) for message in messages]
    if sum(len(_TOMORROW.findall(text)) for text in normalized) != 1:
        return None
    if any(_UNCERTAIN.search(text) for text in normalized):
        return None
    matches = [
        message
        for message, text in zip(messages, normalized, strict=True)
        if _DELIVERY.search(text)
    ]
    if len(matches) != 1:
        return None
    try:
        timestamp = datetime.fromisoformat(matches[0]["date"])
        if timestamp.utcoffset() is None:
            return None
        return (timestamp.date() + timedelta(days=1)).isoformat()
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def relative_delivery_date(messages: list[dict]) -> str | None:
    """Resolve narrow delivery cues, preserving tomorrow's historical behavior."""
    tomorrow = tomorrow_date(messages)
    if tomorrow is not None:
        return tomorrow
    if len(messages) != 1:
        return None
    try:
        text = fold(messages[0]["text"])
    except (KeyError, TypeError):
        return None
    cues = list(_RELATIVE_CUE.finditer(text))
    if len(cues) != 1 or _OTHER_DATE.search(text) or _EXPANDED_UNCERTAIN.search(text):
        return None
    cue = cues[0].group()
    # "por la mañana" is a time of day, not a delivery date.
    if cue == "manana" and re.search(r"\bpor\s+la\s+manana\b", text):
        return None
    if not _EXPANDED_DELIVERY.search(text):
        return None
    try:
        timestamp = datetime.fromisoformat(messages[0]["date"])
        if timestamp.utcoffset() is None:
            return None
        offset = {"hoy": 0, "manana": 1, "pasado manana": 2}[cue]
        return (timestamp.date() + timedelta(days=offset)).isoformat()
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def fill_draft_date(
    proposal: dict | None,
    *,
    intent: str,
    current: dict | None,
    review: bool,
    issue_codes: list[str],
    messages: list[dict],
) -> dict | None:
    """Do not change intent, existing dates, lines or review status."""
    if (
        intent != "new"
        or current is not None
        or not review
        or "delivery_date_mention" not in issue_codes
        or proposal is None
        or not proposal["lines"]
        or proposal["delivery_date"] is not None
    ):
        return proposal
    delivery = relative_delivery_date(messages)
    return {**proposal, "delivery_date": delivery} if delivery is not None else proposal
