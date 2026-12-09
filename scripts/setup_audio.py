"""Explicitly provision an isolated CPU audio runtime; never alter the main venv."""

import argparse
import json
import os
import subprocess
import sys
import venv
from pathlib import Path

MODEL_REVISION = "536b0662742c02347bc0e980a01041f333bce120"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("data/audio-runtime"))
    args = parser.parse_args()
    if sys.version_info[:2] not in {(3, 12), (3, 13), (3, 14)} or sys.maxsize <= 2**32:
        parser.error("Use a supported 64-bit Python 3.12, 3.13 or 3.14.")
    root = args.directory.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    environment = root / "venv"
    venv.EnvBuilder(with_pip=True).create(environment)
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run(
        [
            str(python),
            "-m",
            "pip",
            "--isolated",
            "install",
            "--only-binary=:all:",
            "--index-url",
            "https://pypi.org/simple",
            "faster-whisper==1.2.1",
            "av==18.1.1",
            "ctranslate2==4.9.2",
        ],
        check=True,
    )
    subprocess.run([str(python), "-I", "-m", "pip", "check"], check=True)
    model = root / "model"
    subprocess.run(
        [
            str(python),
            "-I",
            "-c",
            "import sys; from huggingface_hub import snapshot_download; "
            "snapshot_download(repo_id='Systran/faster-whisper-small', "
            "revision=sys.argv[1], local_dir=sys.argv[2], token=False, "
            "endpoint='https://huggingface.co', "
            "allow_patterns=['config.json','model.bin','tokenizer.json',"
            "'vocabulary.txt','preprocessor_config.json'])",
            MODEL_REVISION,
            str(model),
        ],
        check=True,
    )
    if not all(
        (model / name).is_file()
        for name in ("config.json", "model.bin", "tokenizer.json")
    ):
        raise SystemExit("Audio setup did not produce the required local model files.")
    subprocess.run(
        [
            str(python),
            "-I",
            "-c",
            "import sys; from faster_whisper import WhisperModel; "
            "WhisperModel(sys.argv[1], device='cpu', compute_type='int8', "
            "local_files_only=True, cpu_threads=2)",
            str(model),
        ],
        check=True,
    )
    print("Audio runtime installed. It is not enabled yet.")
    print("AUDIO_PYTHON=" + json.dumps(python.as_posix(), ensure_ascii=False))
    print("AUDIO_MODEL_DIR=" + json.dumps(model.as_posix(), ensure_ascii=False))


if __name__ == "__main__":
    main()
