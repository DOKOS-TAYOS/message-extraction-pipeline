"""Compare larger pinned Whisper candidates with the current CPU baseline."""

import argparse
import json
import os
import shutil
import time
from pathlib import Path

from app.audio_worker import decode_ogg, load_transcriber
from scripts.audio_candidate_comparison import noisy
from scripts.evaluate_audio_corpus import audio_path, distance, load_corpus, tokens

CANDIDATES = {
    "whisper-medium": (
        "Systran/faster-whisper-medium",
        "4d9f76bb96174a5625e9ed85e89be563d98d528c",
        "",
    ),
    "whisper-turbo": (
        "dropbox-dash/faster-whisper-large-v3-turbo",
        "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf",
        "",
    ),
    "whisper-large-v3-int8": (
        "mukowaty/faster-whisper-int8",
        "c321651ceafe6604ce5fb776e910f380588d8a5b",
        "faster-whisper-large-v3-int8/",
    ),
}
FILES = {
    "config.json",
    "model.bin",
    "tokenizer.json",
    "vocabulary.txt",
    "vocabulary.json",
    "preprocessor_config.json",
}
REQUIRED = {"config.json", "model.bin", "tokenizer.json"}
MAX_WEIGHT_BYTES = 2_500_000_000


def prepare(name: str, root: Path) -> None:
    from huggingface_hub import HfApi, hf_hub_download, snapshot_download

    repo, revision, prefix = CANDIDATES[name]
    api = HfApi(endpoint="https://huggingface.co", token=False)
    info = api.model_info(repo, revision=revision, files_metadata=True)
    assets = [
        item
        for item in info.siblings
        if item.rfilename in {prefix + file for file in FILES}
    ]
    if (
        not REQUIRED <= {item.rfilename.removeprefix(prefix) for item in assets}
        or any(item.size is None for item in assets)
        or sum(item.size for item in assets) > MAX_WEIGHT_BYTES
    ):
        raise ValueError("Missing or oversized pinned model assets")
    root.mkdir(parents=True, exist_ok=False)
    snapshot_download(
        repo_id=repo,
        revision=revision,
        local_dir=root,
        allow_patterns=[item.rfilename for item in assets],
        token=False,
        endpoint="https://huggingface.co",
    )
    directory = root / prefix
    # The INT8 export omits the upstream 128-Mel feature extractor config.
    if name == "whisper-large-v3-int8":
        config = hf_hub_download(
            repo_id="openai/whisper-large-v3",
            revision="06f233fe06e710322aca913c1bc4249a0d71fce1",
            filename="preprocessor_config.json",
            local_dir=root / "upstream-config",
            token=False,
            endpoint="https://huggingface.co",
        )
        shutil.copyfile(config, directory / "preprocessor_config.json")
    total = sum(
        file.stat().st_size for file in directory.iterdir() if file.is_file()
    )
    if total > MAX_WEIGHT_BYTES:
        raise ValueError("Model exceeds requested download budget")
    print(json.dumps({"model": name, "asset_bytes": total}), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--model", choices=["parakeet-v3", *CANDIDATES], required=True)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    runtime = args.runtime.resolve(strict=True)
    if args.prepare:
        if args.model not in CANDIDATES:
            parser.error("Parakeet is provided by the existing runtime.")
        prepare(args.model, runtime / "research-models" / args.model)
        return
    if args.manifest is None:
        parser.error("Provide --manifest for inference.")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    if args.model == "parakeet-v3":
        engine = "parakeet"
        directory = runtime / "model"
    else:
        engine = "whisper"
        directory = runtime / "research-models" / args.model / CANDIDATES[args.model][2]
    manifest = args.manifest.resolve(strict=True)
    records = load_corpus(manifest, ["original"])
    start = time.monotonic()
    recognize = load_transcriber(directory, engine, "es")
    print(
        json.dumps(
            {"model": args.model, "load_seconds": round(time.monotonic() - start, 3)}
        ),
        flush=True,
    )
    for index, record in enumerate(records):
        waveform = decode_ogg(
            audio_path(manifest.parent, record["variants"]["original"]).read_bytes()
        )
        for condition, audio in (
            ("clean", waveform),
            ("white_10dB", noisy(waveform, 20261210 + index)),
        ):
            start = time.monotonic()
            text = ""
            status = "ok"
            try:
                text = recognize(audio).strip()
                if not text:
                    status = "empty"
            except ValueError:
                status = "rejected"
            elapsed = time.monotonic() - start
            reference = tokens(record["reference"])
            edits = distance(reference, tokens(text))
            print(
                json.dumps(
                    {
                        "model": args.model,
                        "id": record["id"],
                        "condition": condition,
                        "status": status,
                        "transcript": text,
                        "reference_words": len(reference),
                        "edits_failed_as_empty": edits,
                        "wer_lexical": round(edits / len(reference), 4),
                        "seconds_loaded": round(elapsed, 3),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )


if __name__ == "__main__":
    main()
