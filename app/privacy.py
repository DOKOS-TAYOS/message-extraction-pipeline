"""Batch-scoped reversible masking. The mapping never leaves this process."""

import re
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

# Deliberately mask plausible identifiers even if their check digit is wrong.
# IBAN lengths are country-specific; the Spanish format is handled explicitly.
_IBAN_LENGTHS = {
    "AD": 24,
    "AT": 20,
    "BE": 16,
    "BG": 22,
    "CH": 21,
    "CY": 28,
    "CZ": 24,
    "DE": 22,
    "DK": 18,
    "EE": 20,
    "ES": 24,
    "FI": 18,
    "FR": 27,
    "GB": 22,
    "GR": 27,
    "HR": 21,
    "HU": 28,
    "IE": 22,
    "IS": 26,
    "IT": 27,
    "LI": 21,
    "LT": 20,
    "LU": 20,
    "LV": 21,
    "MC": 27,
    "MT": 31,
    "NL": 18,
    "NO": 15,
    "PL": 28,
    "PT": 25,
    "RO": 24,
    "SE": 24,
    "SI": 19,
    "SK": 24,
    "TR": 26,
    "AL": 28,
    "AE": 23,
    "SA": 24,
    "UA": 29,
    "XK": 20,
    "BR": 29,
    "QA": 29,
    "AZ": 28,
    "BA": 20,
    "BH": 22,
    "BI": 27,
    "BY": 28,
    "CR": 22,
    "DO": 28,
    "EG": 29,
    "FO": 18,
    "GE": 22,
    "GI": 23,
    "GL": 18,
    "GT": 28,
    "IL": 23,
    "IQ": 23,
    "JO": 30,
    "KW": 30,
    "KZ": 20,
    "LB": 28,
    "LC": 32,
    "LY": 25,
    "MD": 24,
    "ME": 22,
    "MK": 19,
    "MN": 20,
    "MR": 27,
    "MU": 30,
    "NI": 28,
    "OM": 23,
    "PK": 24,
    "PS": 29,
    "RU": 33,
    "SC": 31,
    "SD": 18,
    "SM": 27,
    "SO": 23,
    "ST": 25,
    "SV": 28,
    "TL": 23,
    "TN": 24,
    "VA": 22,
    "VG": 24,
    "YE": 30,
}
_IBANS = [
    (
        code,
        re.compile(
            r"(?<![\w])"
            + code
            + r"[\s-]*\d[\s-]*\d"
            + r"(?:[\s-]*"
            + (r"[0-9]" if code == "ES" else r"[A-Z0-9]")
            + r"){"
            + str(length - 4)
            + r"}(?![\w])",
            re.I,
        ),
    )
    for code, length in _IBAN_LENGTHS.items()
]
_PATTERNS = (
    ("IBAN", re.compile(r"(?<!\w)[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}(?!\w)", re.I)),
    (
        "EMAIL",
        re.compile(r"(?<![\w.+-])[\w.!#$%&'*+/=?^`{|}~+-]+@[\w-]+(?:\.[\w-]+)+", re.I),
    ),
    ("DNI", re.compile(r"(?<!\w)\d(?:[\s.-]?\d){7}[\s-]?[A-Z](?!\w)", re.I)),
    ("NIE", re.compile(r"(?<!\w)[XYZ][\s-]?\d(?:[\s.-]?\d){6}[\s-]?[A-Z](?!\w)", re.I)),
    ("NIF", re.compile(r"(?<!\w)[KLM][\s-]?\d(?:[\s.-]?\d){6}[\s-]?[A-Z](?!\w)", re.I)),
    (
        "CIF",
        re.compile(
            r"(?<!\w)[ABCDEFGHJNPQRSUVW][\s-]?\d(?:[\s.-]?\d){6}[\s-]?[0-9A-Z](?!\w)",
            re.I,
        ),
    ),
    ("PHONE", re.compile(r"(?<!\w)(?:\+34[\s-]?)?[6789](?:[\s-]?\d){8}(?!\w)")),
)
_TOKEN = re.compile(r"\[PII_[A-Z]+_[a-f0-9]{32}\]")


@dataclass
class Masking:
    values: dict[str, str] = field(default_factory=dict, repr=False)
    _tokens: dict[tuple[str, str], str] = field(default_factory=dict, repr=False)

    def mask(self, text: str, identifiers: tuple[str, ...] = ()) -> str:
        spans: list[tuple[int, int, str]] = []
        # User-supplied placeholder-looking text cannot become an active token.
        spans.extend((m.start(), m.end(), "LITERAL") for m in _TOKEN.finditer(text))
        for _, pattern in _IBANS:
            spans.extend((m.start(), m.end(), "IBAN") for m in pattern.finditer(text))
        for kind, pattern in _PATTERNS:
            spans.extend((m.start(), m.end(), kind) for m in pattern.finditer(text))
        for value in identifiers:
            if value:
                # Short account codes must not be leaked, but do not match them
                # inside unrelated words. Retain the existing long-ID behavior.
                pattern = re.escape(value)
                if len(value) < 5:
                    pattern = r"(?<!\w)" + pattern + r"(?!\w)"
                spans.extend(
                    (m.start(), m.end(), "SENDER")
                    for m in re.finditer(pattern, text)
                )
        # Prefer the longest span at a given position; merge overlapping matches
        # so fragments of identifiers are not disclosed.
        merged: list[tuple[int, int, str]] = []
        for start, end, kind in sorted(spans, key=lambda s: (s[0], -s[1])):
            if merged and start < merged[-1][1]:
                a, b, k = merged[-1]
                merged[-1] = (a, max(b, end), k)
            else:
                merged.append((start, end, kind))
        pieces = []
        cursor = 0
        for start, end, kind in merged:
            value = text[start:end]
            key = (kind, value)
            if key not in self._tokens:
                token = f"[PII_{kind}_{uuid4().hex}]"
                self._tokens[key] = token
                self.values[token] = value
            pieces.extend((text[cursor:start], self._tokens[key]))
            cursor = end
        pieces.append(text[cursor:])
        return "".join(pieces)

    def mask_tree(self, value: Any, identifiers: tuple[str, ...] = ()) -> Any:
        """Mask values in JSON-like inputs, never structural keys."""
        if isinstance(value, str):
            return self.mask(value, identifiers)
        if isinstance(value, (list, tuple)):
            return [self.mask_tree(v, identifiers) for v in value]
        if isinstance(value, dict):
            if any(not isinstance(k, str) or self.mask(k) != k for k in value):
                raise ValueError("Request data must use non-sensitive string keys")
            return {k: self.mask_tree(v, identifiers) for k, v in value.items()}
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            # Numeric identifiers in generic tasks must be supplied as strings
            # so restoration preserves their exact representation and type.
            text = str(value)
            if self.mask(text, identifiers) != text:
                raise ValueError("Sensitive numeric value: pass identifiers as strings")
        if value is None or isinstance(value, (bool, int, float)):
            return value
        raise TypeError("Request data must be JSON-compatible")

    def restore(self, text: str) -> str:
        """Call only for explicitly authorized output fields, never recursively."""

        def replace(match: re.Match[str]) -> str:
            token = match.group()
            if token not in self.values:
                raise ValueError("Unknown pseudonym in output")
            return self.values[token]

        return _TOKEN.sub(replace, text)

    def restore_identifier(self, token: str, kind: str) -> str:
        """Restore exactly one known token of the expected type, not free text."""
        if (
            not _TOKEN.fullmatch(token)
            or not token.startswith(f"[PII_{kind}_")
            or token not in self.values
        ):
            raise ValueError("Unknown or mismatched pseudonym")
        return self.values[token]
