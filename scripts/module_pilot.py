"""Check an explicitly selected local module pilot, without starting inference."""

import argparse

from app.module_pilot import open_pilot, preflight_pilot
from app.settings import Settings


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "check"))
    args = parser.parse_args(argv)
    settings = Settings.from_env(allow_pilot=True)
    if args.mode == "preflight":
        preflight_pilot(settings)
    else:
        open_pilot(settings)
    print(f"Supervised {settings.module} {args.mode} passed.")


if __name__ == "__main__":
    main()
