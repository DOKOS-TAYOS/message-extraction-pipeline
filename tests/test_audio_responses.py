"""Offline validation of transcript and provider response boundaries."""

import json

import pytest

from app.audio import _gemini_response, _validated_transcript


@pytest.mark.parametrize(
    "value",
    [
        None,
        123,
        "",
        "   ",
        "...",
        "[inaudible]",
        "[INAUDIBLE] [inaudible].",
        "¡?!",
        "a" * 100_001,
        "\ud800",
    ],
    ids=[
        "none",
        "numeric",
        "empty",
        "whitespace",
        "ellipsis",
        "inaudible",
        "repeated-inaudible",
        "punctuation",
        "oversized",
        "surrogate",
    ],
)
def test_reject_unusable_transcript(value: object) -> None:
    with pytest.raises(ValueError):
        _validated_transcript(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (" Dos cajas ", "Dos cajas"),
        ("[inaudible] dos cajas", "[inaudible] dos cajas"),
        ("2", "2"),
        ("Sí, mañana.", "Sí, mañana."),
    ],
)
def test_preserve_usable_transcript(value: str, expected: str) -> None:
    assert _validated_transcript(value) == expected


@pytest.mark.parametrize(
    "payload",
    [
        {"promptFeedback": None},
        {"candidates": [None]},
        {"candidates": [{"finishReason": "STOP", "content": None}]},
        {"candidates": [{"finishReason": "STOP", "content": {"parts": None}}]},
        {"candidates": [{"finishReason": "STOP", "content": {"parts": [None]}}]},
    ],
)
def test_gemini_rejects_malformed_response_shape(payload: dict) -> None:
    with pytest.raises(ValueError):
        _gemini_response(payload)


@pytest.mark.parametrize("usage", [None, [], "bad", {"totalTokenCount": -1}])
def test_gemini_rejects_malformed_usage(usage: object) -> None:
    payload = {
        "candidates": [
            {
                "finishReason": "STOP",
                "content": {
                    "parts": [{"text": json.dumps({"transcript": "Dos cajas"})}]
                },
            }
        ],
        "usageMetadata": usage,
    }
    with pytest.raises(ValueError):
        _gemini_response(payload)
