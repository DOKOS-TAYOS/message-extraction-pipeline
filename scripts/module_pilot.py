"""Check an explicitly selected local module pilot, without starting inference."""

import argparse
import os

import httpx
import uvicorn

from app.module_pilot import open_pilot, preflight_pilot
from app.pilot_app import create_pilot_app
from app.providers import make_provider
from app.settings import Settings
from app.sources import source_configs


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "check", "serve"))
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args(argv)
    settings = Settings.from_env(allow_pilot=True)
    if args.mode == "serve":
        token = os.environ.get("MEP_PILOT_TOKEN", "")
        if settings.module == "time_tracking":
            if settings.ai_provider != "llama_cpp":
                parser.error(
                    "Time pilot serves only a configured loopback llama-server."
                )
            settings.validate_provider(require_key=False)
            keys = {
                source: os.environ.get(name, "")
                for source, name in source_configs(settings.json_sources).items()
            }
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
                uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
        else:
            app = create_pilot_app(settings, token=token, actor=settings.admin_user)
            uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
        return
    if args.mode == "preflight":
        preflight_pilot(settings)
    else:
        open_pilot(settings)
    print(f"Supervised {settings.module} {args.mode} passed.")


if __name__ == "__main__":
    main()
