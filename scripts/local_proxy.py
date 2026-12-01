"""Create a Caddy allowlist for the configured native ingress adapters."""

import argparse
import os
from pathlib import Path

from app.settings import Settings
from app.sources import source_configs
from deployment.caddy_config import PublicRoute, render_caddyfile


def public_routes(
    settings: Settings, public_json: list[str]
) -> tuple[PublicRoute, ...]:
    if settings.demo:
        raise ValueError("Do not expose demo installations publicly.")
    configured = source_configs(settings.json_sources)
    if not set(public_json) <= set(configured):
        raise ValueError("An explicitly public JSON source is not configured.")
    routes = []
    if settings.meta_phone_id or source_configs(settings.whatsapp_sources):
        routes.append(PublicRoute("/webhook", ("GET", "POST")))
    for name in sorted(set(public_json)):
        routes.append(PublicRoute(f"/ingest/{name}", ("POST",)))
    return tuple(routes)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--public-json", action="append", default=[])
    parser.add_argument("--output", type=Path, default=Path("Caddyfile.local"))
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    settings = Settings.from_env()
    settings.validate()
    text = render_caddyfile(
        args.domain or os.environ.get("DOMAIN", ""),
        args.port,
        public_routes(settings, args.public_json),
    )
    with args.output.open("w" if args.replace else "x", encoding="utf-8") as stream:
        stream.write(text)
    print("Caddy configuration written. Validate it before starting Caddy.")


if __name__ == "__main__":
    main()
