"""Explicitly provision an isolated CPU audio runtime; never alter the main venv."""

import argparse
import json
import os
import subprocess
import sys
import venv
from pathlib import Path

MODELS = {
    "whisper": (
        "Systran/faster-whisper-small",
        "536b0662742c02347bc0e980a01041f333bce120",
        ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"],
    ),
    "parakeet": (
        "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
        "876ff91b4ab4b89c328afdb2b27ff879d3e42f87",
        [
            "encoder.int8.onnx",
            "decoder.int8.onnx",
            "joiner.int8.onnx",
            "tokens.txt",
        ],
    ),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("data/audio-runtime"))
    parser.add_argument("--engine", choices=MODELS, default="whisper")
    args = parser.parse_args()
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
    # Retain the common local decoder and Silero VAD from faster-whisper;
    # only one set of speech-recognition weights is provisioned.
    if args.engine == "parakeet":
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
    subprocess.run([str(python), "-I", "-m", "pip", "check"], check=True)
    model = root / "model"
    repo, revision, patterns = MODELS[args.engine]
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
            json.dumps(patterns),
        ],
        check=True,
    )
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
    subprocess.run(
        [
            str(python),
            "-I",
            str(worker),
            str(model),
            "es",
            args.engine,
            "--check",
        ],
        env=env,
        timeout=120,
        check=True,
    )
    print("Audio runtime installed. It is not enabled yet.")
    print("AUDIO_PYTHON=" + json.dumps(python.as_posix(), ensure_ascii=False))
    print("AUDIO_MODEL_DIR=" + json.dumps(model.as_posix(), ensure_ascii=False))
    print("AUDIO_ENGINE=" + args.engine)


if __name__ == "__main__":
    main()
