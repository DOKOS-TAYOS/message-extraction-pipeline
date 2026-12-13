"""Check an explicitly selected local module pilot, without starting inference."""

import argparse
import os
from pathlib import Path
from threading import Event, Thread

import httpx
import uvicorn
from fastapi import FastAPI

from app.module_pilot import open_pilot, preflight_pilot
from app.pilot_app import create_pilot_app
from app.providers import make_provider
from app.settings import Settings
from app.sources import source_configs


def serve(app: FastAPI, port: int, stop_file: Path | None) -> None:
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            access_log=False,
            timeout_graceful_shutdown=15 if stop_file else None,
        )
    )
    finished = Event()

    def watch() -> None:
        while not finished.wait(0.25):
            if stop_file is not None and stop_file.exists():
                server.should_exit = True
                return

    if stop_file is not None:
        if stop_file.exists():
            return
        Thread(target=watch, daemon=True).start()
    try:
        server.run()
    finally:
        finished.set()
    if not server.started and (stop_file is None or not stop_file.exists()):
        raise SystemExit(1)


def service_options(settings: Settings) -> tuple[str, dict[str, str], bool]:
    """Fail closed before creating a database or opening a provider client."""
    token = os.environ.get("MEP_PILOT_TOKEN", "")
    if (
        len(token) < 32
        or not token.isascii()
        or any(c.isspace() for c in token)
        or token in {settings.api_key, settings.ai_api_key}
        or not settings.admin_user.strip()
        or len(settings.admin_user) > 128
    ):
        raise ValueError("Invalid pilot operator credentials.")
    keys: dict[str, str] = {}
    local = settings.module == "time_tracking" or settings.ai_daily_call_limit > 0
    if local:
        if settings.ai_provider != "llama_cpp":
            raise ValueError("Pilot extraction requires a loopback llama-server.")
        settings.validate_provider(require_key=False)
        if (
            not 1 <= settings.ai_daily_call_limit <= 10_000
            or not settings.model.strip()
        ):
            raise ValueError("Invalid pilot call budget.")
    if settings.module == "time_tracking":
        keys = {
            source: os.environ.get(name, "")
            for source, name in source_configs(settings.json_sources).items()
        }
        if (
            not keys
            or token in keys.values()
            or len(set(keys.values())) != len(keys)
            or any(len(key.encode()) < 32 for key in keys.values())
            or not 0.1 <= settings.worker_interval <= 60
            or not 0 <= settings.text_retention_days <= 3650
        ):
            raise ValueError("Invalid time pilot configuration.")
    return token, keys, local


def main(argv: list[str] | None = None, *, stop_file: Path | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "check", "serve"))
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--service", action="store_true")
    args = parser.parse_args(argv)
    settings = Settings.from_env(allow_pilot=True)
    if args.mode == "serve" or args.service:
        token, keys, local = service_options(settings)
        if args.mode == "serve":
            if local:
                with httpx.Client(
                    timeout=settings.ai_timeout_seconds,
                    trust_env=False,
                    transport=httpx.HTTPTransport(retries=0),
                ) as client:
                    app = create_pilot_app(
                        settings,
                        token=token,
                        actor=settings.admin_user,
                        provider=make_provider(client, settings),
                        secrets=keys,
                    )
                    serve(app, args.port, stop_file)
            else:
                app = create_pilot_app(settings, token=token, actor=settings.admin_user)
                serve(app, args.port, stop_file)
            return
    if args.mode == "preflight":
        preflight_pilot(settings)
    else:
        open_pilot(settings)
    print(f"Supervised {settings.module} {args.mode} passed.")


if __name__ == "__main__":
    main()
