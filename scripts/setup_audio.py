"""Provision pinned CPU speech models or a decoder-only independent runtime."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import venv
from pathlib import Path

WHISPER_FILES = [
    "config.json",
    "model.bin",
    "tokenizer.json",
    "vocabulary.txt",
    "vocabulary.json",
    "preprocessor_config.json",
]
COHERE_MODEL = "cohere-transcribe-2-nano-q8_0.gguf"
COHERE_BYTES = 504_498_240
COHERE_SHA256 = "190d17c4cc5eb57cea55d4b8dae41ec1c033c6f7e8a7bd1efcd526d0cc4e9037"
CRISPASR_REQUIREMENT = (
    "crispasr==0.8.57 "
    "--hash=sha256:f573947be59a86e86563d68a61bc0feb920abf9cc7c47e33a689256bfbb71776 "
    "--hash=sha256:d4f70fb5ce15cc15d4f17ce9f525191f21727e83d7afdbadcc41a3da6b7c7ca6"
)
MODELS = {
    "cohere-nano": (
        "cohere",
        "Apache-2.0",
        "cstr/cohere-transcribe-2.0-nano-GGUF",
        "e6ea048e799a67d0d41085ccb48d72f34a6aaecb",
        [COHERE_MODEL],
        "experimental Spanish CPU candidate; native synthetic tests passed",
    ),
    "whisper-base": (
        "whisper",
        "MIT",
        "Systran/faster-whisper-base",
        "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66",
        WHISPER_FILES,
        "lightweight candidate; correct clean human orders, noise errors",
    ),
    "whisper-medium": (
        "whisper",
        "MIT",
        "Systran/faster-whisper-medium",
        "4d9f76bb96174a5625e9ed85e89be563d98d528c",
        WHISPER_FILES,
        "higher-capacity contrast candidate; verify target CPU performance",
    ),
    "whisper-small": (
        "whisper",
        "MIT",
        "Systran/faster-whisper-small",
        "536b0662742c02347bc0e980a01041f333bce120",
        WHISPER_FILES,
        "multilingual; prior unit error",
    ),
    "parakeet-v3": (
        "parakeet",
        "CC-BY-4.0",
        "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
        "876ff91b4ab4b89c328afdb2b27ff879d3e42f87",
        [
            "encoder.int8.onnx",
            "decoder.int8.onnx",
            "joiner.int8.onnx",
            "tokens.txt",
        ],
        "recommended experimental multilingual candidate; attribution required",
    ),
    "whisper-es-small": (
        "whisper",
        "Apache-2.0",
        "EtMmohammedHafsati/es__HiTZ__whisper-small-es__int8",
        "e716c59755ac09b30f79833421de021ade93d2b9",
        WHISPER_FILES,
        "Spanish HiTZ fine-tune, third-party CT2 export; evaluation only",
    ),
}
LEGACY_MODELS = {"whisper": "whisper-small", "parakeet": "parakeet-v3"}


def selected_models(
    args: argparse.Namespace, parser: argparse.ArgumentParser
) -> list[str]:
    selected = args.model or [LEGACY_MODELS[args.engine or "whisper"]]
    if len(set(selected)) != len(selected):
        parser.error("Select each model only once.")
    if args.mit_weights_only and any(MODELS[name][1] != "MIT" for name in selected):
        parser.error(
            "Selected weights are not MIT; use an MIT model from --list-models."
        )
    return selected


def model_asset_sizes(python: Path, selected: list[str]) -> dict[str, int]:
    """Resolve all pinned model assets before downloading any weights."""
    specs = {
        name: [MODELS[name][2], MODELS[name][3], MODELS[name][4]] for name in selected
    }
    result = subprocess.run(
        [
            str(python),
            "-I",
            "-c",
            "import json,sys; from huggingface_hub import HfApi\n"
            "api=HfApi(endpoint='https://huggingface.co', token=False)\n"
            "sizes={}\n"
            "for name,(repo,revision,files) in json.loads(sys.argv[1]).items():\n"
            "    info=api.model_info(repo, revision=revision, files_metadata=True)\n"
            "    assets=[s for s in info.siblings if s.rfilename in files]\n"
            "    if info.sha != revision or not assets or any(\n"
            "        type(s.size) is not int or s.size <= 0 for s in assets):\n"
            "        raise ValueError('Missing pinned model asset metadata')\n"
            "    sizes[name]=sum(s.size for s in assets)\n"
            "print(json.dumps(sizes))",
            json.dumps(specs),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    sizes = json.loads(result.stdout)
    if (
        not isinstance(sizes, dict)
        or set(sizes) != set(selected)
        or any(type(size) is not int or size <= 0 for size in sizes.values())
    ):
        raise ValueError("Invalid pinned model asset sizes")
    return sizes


def check_model_budget(sizes: dict[str, int], limit: int) -> None:
    total = sum(sizes.values())
    if limit <= 0 or total > limit:
        raise ValueError(f"Model assets require {total} bytes; budget is {limit} bytes")


def installed_asset_bytes(model: Path, files: list[str]) -> int:
    return sum(
        (model / name).stat().st_size for name in files if (model / name).is_file()
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("data/audio-runtime"))
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--engine", choices=LEGACY_MODELS)
    selection.add_argument("--model", choices=MODELS, action="append")
    selection.add_argument("--decoder-only", action="store_true")
    parser.add_argument("--list-models", action="store_true")
    parser.add_argument("--mit-weights-only", action="store_true")
    parser.add_argument(
        "--max-model-bytes", type=int, help="Optional aggregate model asset byte limit."
    )
    args = parser.parse_args()
    if args.list_models:
        for name, (engine, license_id, _, _, _, note) in MODELS.items():
            print(f"{name}: {engine}, {license_id}; {note}")
        return
    if args.decoder_only and args.mit_weights_only:
        parser.error("--mit-weights-only requires a model selection.")
    if args.max_model_bytes is not None and (
        args.decoder_only or args.max_model_bytes <= 0
    ):
        parser.error("--max-model-bytes requires models and a positive byte limit.")
    selected = [] if args.decoder_only else selected_models(args, parser)
    if sys.version_info[:2] not in {(3, 12), (3, 13), (3, 14)} or sys.maxsize <= 2**32:
        parser.error("Use a supported 64-bit Python 3.12, 3.13 or 3.14.")
    root = args.directory.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    environment = root / "venv"
    venv.EnvBuilder(with_pip=True).create(environment)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    packages = [
        "faster-whisper==1.2.1",
        "av==18.1.1",
        "ctranslate2==4.9.2",
    ]
    if args.decoder_only:
        packages = ["av==18.1.1", "numpy==2.5.5"]
    if any(MODELS[name][0] == "parakeet" for name in selected):
        packages.append("sherpa-onnx==2.0.3")
    subprocess.run(
        [
            str(python),
            "-I",
            "-m",
            "pip",
            "--isolated",
            "install",
            "--only-binary=:all:",
            "--index-url",
            "https://pypi.org/simple",
            *packages,
        ],
        check=True,
    )
    if "cohere-nano" in selected:
        requirements = root / "crispasr-pinned.txt"
        requirements.write_text(CRISPASR_REQUIREMENT + "\n", encoding="ascii")
        subprocess.run(
            [
                str(python),
                "-I",
                "-m",
                "pip",
                "--isolated",
                "install",
                "--only-binary=:all:",
                "--no-deps",
                "--require-hashes",
                "--index-url",
                "https://pypi.org/simple",
                "-r",
                str(requirements),
            ],
            check=True,
        )
    subprocess.run([str(python), "-I", "-m", "pip", "check"], check=True)
    worker = Path(__file__).resolve().parents[1] / "app" / "audio_worker.py"
    env = {
        key: os.environ[key]
        for key in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "TMPDIR")
        if key in os.environ
    }
    env.update(
        {
            "HF_HUB_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "CUDA_VISIBLE_DEVICES": "",
            "OMP_NUM_THREADS": "4",
        }
    )
    if args.decoder_only:
        subprocess.run(
            [str(python), "-I", str(worker), "--check-decoder"],
            env=env,
            timeout=30,
            check=True,
        )
        print("Decoder runtime installed; no recognition weights downloaded.")
        print("AUDIO_PYTHON=" + json.dumps(python.as_posix(), ensure_ascii=False))
        print("AUDIO_ENGINE=gemini")
        print("Cloud audio remains disabled; see docs/AUDIO.md before enabling.")
        return
    planned_sizes = None
    if args.max_model_bytes is not None:
        planned_sizes = model_asset_sizes(python, selected)
        check_model_budget(planned_sizes, args.max_model_bytes)
        print(f"Planned model asset bytes: {sum(planned_sizes.values())}", flush=True)
    installed = []
    for name in selected:
        engine, license_id, repo, revision, patterns, note = MODELS[name]
        # Preserve the old --engine directory layout; catalog selections are named.
        model = root / "models" / name if args.model else root / "model"
        print(f"Installing {name} ({license_id}): {note}", flush=True)
        subprocess.run(
            [
                str(python),
                "-I",
                "-c",
                "import json,sys; from huggingface_hub import snapshot_download; "
                "snapshot_download(repo_id=sys.argv[1], revision=sys.argv[2], "
                "local_dir=sys.argv[3], token=False, endpoint='https://huggingface.co', "
                "allow_patterns=json.loads(sys.argv[4]))",
                repo,
                revision,
                str(model),
                json.dumps([*patterns, "README.md", "LICENSE", "LICENSE-*", "NOTICE"]),
            ],
            check=True,
        )
        asset_bytes = installed_asset_bytes(model, patterns)
        if planned_sizes is not None and asset_bytes != planned_sizes[name]:
            raise ValueError("Installed model asset size differs from pinned metadata")
        if name == "cohere-nano":
            asset = model / COHERE_MODEL
            if asset.stat().st_size != COHERE_BYTES:
                raise ValueError("Unexpected Cohere model size")
            with asset.open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != COHERE_SHA256:
                    raise ValueError("Unexpected Cohere model checksum")
        subprocess.run(
            [
                str(python),
                "-I",
                str(worker),
                str(model),
                "es",
                engine,
                "--check",
            ],
            env=env,
            timeout=120,
            check=True,
        )
        installed.append(
            {
                "id": name,
                "engine": engine,
                "license": license_id,
                "repo": repo,
                "revision": revision,
                "directory": model.as_posix(),
                "asset_bytes": asset_bytes,
                "note": note,
            }
        )
    (root / "catalog.json").write_text(
        json.dumps(installed, indent=2) + "\n", encoding="utf-8"
    )
    print("Audio runtime installed. It is not enabled yet.")
    print(
        "Installed model asset bytes:", sum(item["asset_bytes"] for item in installed)
    )
    print("Select one primary configuration; optionally configure a secondary model.")
    for item in installed:
        print(f"# {item['id']} ({item['license']})")
        print("AUDIO_PYTHON=" + json.dumps(python.as_posix(), ensure_ascii=False))
        print("AUDIO_MODEL_DIR=" + json.dumps(item["directory"], ensure_ascii=False))
        print("AUDIO_ENGINE=" + item["engine"])


if __name__ == "__main__":
    main()
