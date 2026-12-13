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
    delivery = tomorrow_date(messages)
    return {**proposal, "delivery_date": delivery} if delivery is not None else proposal
