"""Run installed Python code with machine configuration kept in ProgramData."""

import argparse
import os
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["check", "app", "proxy"])
    parser.add_argument("--state-dir", required=True, type=Path)
    parser.add_argument("--public-json", action="append", default=[])
    parser.add_argument("--proxy-output", type=Path)
    parser.add_argument("--proxy-storage", type=Path)
    args = parser.parse_args()
    state = args.state_dir.resolve(strict=True)
    # The installed code is administrator-owned; never import from ProgramData.
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root))
    os.chdir(state)
    os.environ["MEP_ENV_FILE"] = str(state / ".env")
    pipeline = state / "pipeline.toml"
    if pipeline.is_file():
        os.environ["MEP_PIPELINE_FILE"] = str(pipeline)
    else:
        os.environ.pop("MEP_PIPELINE_FILE", None)
    os.environ["DATA_DIR"] = str(state / "data")
    os.environ["MAPPING_FILE"] = str(state / "config" / "mapping.json")

    from app.settings import Settings

    settings = Settings.from_env()
    settings.validate()
    if args.mode == "app":
        from scripts.run import main as run

        run([], stop_file=state / "stop.request")
    elif args.mode == "check":
        from app.main import create_app

        create_app(settings, start_worker=False)
        print("Configuration, catalog, output and local database checked.")
    else:
        from deployment.caddy_config import render_caddyfile
        from scripts.local_proxy import public_routes

        text = render_caddyfile(
            os.environ.get("DOMAIN", ""),
            8000,
            public_routes(settings, args.public_json),
            storage=args.proxy_storage.as_posix() if args.proxy_storage else "",
        )
        target = args.proxy_output or state / "Caddyfile.local"
        with target.open("x", encoding="utf-8") as stream:
            stream.write(text)
        print("Public ingress configuration generated.")


if __name__ == "__main__":
    main()
