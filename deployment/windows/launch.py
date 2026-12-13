"""Run installed Python code with machine configuration kept in ProgramData."""

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path


def supervise(state: Path) -> None:
    """Restart the app on child exit, including when started on demand."""
    stop_file = state / "stop.request"
    command = [
        sys.executable,
        "-I",
        str(Path(__file__).resolve()),
        "serve",
        "--state-dir",
        str(state),
    ]
    for attempt in range(4):
        if stop_file.exists():
            return
        subprocess.run(command, check=False)
        if stop_file.exists():
            return
        if attempt < 3:
            time.sleep(5)
    raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        choices=[
            "check",
            "preflight",
            "app",
            "serve",
            "proxy",
            "pilot-preflight",
            "pilot-check",
            "pilot-serve",
            "installation-module",
            "seed-catalog",
        ],
    )
    parser.add_argument("--state-dir", required=True, type=Path)
    parser.add_argument("--public-json", action="append", default=[])
    parser.add_argument("--proxy-output", type=Path)
    parser.add_argument("--catalog-source", type=Path)
    parser.add_argument("--proxy-storage", type=Path)
    args = parser.parse_args()
    state = args.state_dir.resolve(strict=True)
    if args.mode == "app":
        supervise(state)
        return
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

    if args.mode in {"pilot-preflight", "pilot-check", "pilot-serve"}:
        from scripts.module_pilot import main as pilot

        pilot([args.mode.removeprefix("pilot-")])
        return

    from app.settings import Settings

    settings = Settings.from_env(allow_pilot=True)
    from app.module_spec import ORDERS, TIME_TRACKING, WORK_REPORTS

    marker = state / "installation-module"
    if (
        marker.is_file()
        and marker.read_text(encoding="ascii").strip() != settings.module
    ):
        raise ValueError("An installation cannot change its active module.")
    for module in (ORDERS, TIME_TRACKING, WORK_REPORTS):
        if module.identifier != settings.module:
            for suffix in ("", "-wal", "-shm", "-journal"):
                path = settings.data / (module.database_filename + suffix)
                if path.exists() or path.is_symlink():
                    raise ValueError("Inactive module database in installed state.")
    if args.mode == "installation-module":
        print(settings.module)
        return
    if args.mode == "seed-catalog":
        if settings.module == "orders" or args.catalog_source is None:
            raise ValueError("An explicit pilot catalog is required.")
        from app.install_catalog import seed_catalog

        seed_catalog(args.catalog_source, settings.data / "catalog")
        return
    if settings.module != "orders":
        from scripts.module_pilot import main as pilot

        if args.mode == "preflight":
            pilot(["preflight", "--service"])
        elif args.mode == "check":
            pilot(["check", "--service"])
        elif args.mode == "serve":
            pilot(["serve", "--port", "8000"], stop_file=state / "stop.request")
        else:
            raise ValueError("Public proxy is not supported for supervised modules.")
        return

    settings.validate()
    if args.mode == "serve":
        from scripts.run import main as run

        run([], stop_file=state / "stop.request")
    elif args.mode == "preflight":
        from app.main import load_catalog_and_output

        load_catalog_and_output(settings)
        print("Configuration, catalog and output checked without opening the database.")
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
