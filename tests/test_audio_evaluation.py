"""Offline corpus-evaluation tests with no model or customer data."""

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from scripts.evaluate_audio_corpus import (
    audio_path,
    csv_text,
    distance,
    installed_models,
    load_corpus,
    run_note,
    tokens,
)


def test_lexical_metrics_preserve_decimal_quantities() -> None:
    assert tokens("1,25 litros; DOS cajas") == ["1,25", "litros", "dos", "cajas"]
    assert distance(tokens("1,25 litros"), tokens("1,75 litros")) == 1
    assert distance(tokens("dos cajas"), []) == 2


def test_corpus_hash_and_scope(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    data = b"OggS synthetic"
    (corpus / "note.ogg").write_bytes(data)
    (tmp_path / "outside.ogg").write_bytes(data)
    entry = {"path": "note.ogg", "sha256": hashlib.sha256(data).hexdigest()}
    manifest = corpus / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "recordings": [
                    {
                        "id": "note",
                        "duration_seconds": 1,
                        "reference": "dos cajas",
                        "variants": {"original": entry},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    assert len(load_corpus(manifest, ["original"])) == 1
    with pytest.raises(ValueError, match="inside the corpus"):
        audio_path(corpus, {**entry, "path": "../outside.ogg"})
    (corpus / "note.ogg").write_bytes(b"OggS changed")
    with pytest.raises(ValueError, match="SHA-256"):
        load_corpus(manifest, ["original"])


@pytest.mark.parametrize(
    ("code", "output", "expected"),
    [
        (0, b'"dos cajas"', "ok"),
        (1, b"", "worker_exit_1"),
        (0, b"no", "invalid_output_or_runtime"),
        (0, b"null", "empty_or_invalid"),
    ],
)
def test_note_status(
    monkeypatch: pytest.MonkeyPatch, code: int, output: bytes, expected: str
) -> None:
    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        assert kwargs["input"] == b"OggS"
        assert kwargs["timeout"] == 240
        return subprocess.CompletedProcess(command, code, stdout=output)

    monkeypatch.setattr("scripts.evaluate_audio_corpus.subprocess.run", run)
    status, _, elapsed = run_note(["local-worker"], b"OggS", {})
    assert status == expected
    assert elapsed >= 0


def test_csv_spreadsheet_formula_is_escaped() -> None:
    assert csv_text(" =1+1") == "' =1+1"
    assert csv_text("dos cajas") == "dos cajas"


def test_catalog_recognizes_native_cohere(tmp_path: Path) -> None:
    model = tmp_path / "models" / "cohere-nano"
    model.mkdir(parents=True)
    (tmp_path / "catalog.json").write_text(
        json.dumps([{"id": "cohere-nano", "engine": "cohere"}]), encoding="utf-8"
    )
    assert installed_models(tmp_path) == [("cohere-nano", "cohere", model)]
