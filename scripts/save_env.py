"""Save existing application environment variables privately, without printing values."""

import argparse
import os
import re
from pathlib import Path

from app.settings import Settings
from app.sources import source_configs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".env"))
    args = parser.parse_args()
    template = Path(".env.example").read_text(encoding="utf-8")
    keys = re.findall(r"^([A-Z][A-Z0-9_]*)=", template, re.MULTILINE)
    settings = Settings.from_env()
    settings.validate()
    keys += ["MAPPING_FILE"]
    keys += list(source_configs(settings.json_sources).values())
    values = {}
    for key in dict.fromkeys(keys):
        if key not in os.environ:
            continue
        value = os.environ[key]
        # Restrict to portable literal single-line values. No interpolation.
        if any(c in value for c in ("'", "\\", "\n", "\r", "\x00")):
            # Windows paths can safely use forward slashes.
            if key in {"DATA_DIR", "MAPPING_FILE"}:
                value = value.replace("\\", "/")
            if any(c in value for c in ("'", "\\", "\n", "\r", "\x00")):
                parser.error(f"{key} requires manual dotenv quoting.")
        values[key] = value
    text = "# Private local configuration. Never commit or share.\n"
    text += "".join(f"{key}='{value}'\n" for key, value in values.items())
    fd = os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    print("Private configuration saved. Existing environment takes precedence.")


if __name__ == "__main__":
    main()
