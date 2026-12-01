"""Deployment generation is independently testable on Linux and Windows."""

import pytest

from app.settings import Settings
from deployment.caddy_config import PublicRoute, render_caddyfile
from scripts.local_proxy import public_routes


def test_only_configured_webhook_and_opt_in_json_are_public() -> None:
    settings = Settings(
        demo=False,
        meta_phone_id="123",
        json_sources='{"remote":"REMOTE_SECRET","local":"LOCAL_SECRET"}',
    )
    text = render_caddyfile(
        "orders.example.com", 8000, public_routes(settings, ["remote"])
    )
    assert "path /webhook" in text
    assert "method GET POST" in text
    assert "path /ingest/remote" in text
    assert "method POST" in text
    assert "reverse_proxy 127.0.0.1:8000" in text
    assert "admin off" in text
    assert 'respond "Not Found" 404' in text
    assert "/ingest/local" not in text
    assert "/api" not in text
    assert "/health" not in text
    with pytest.raises(ValueError):
        public_routes(settings, ["unknown"])


@pytest.mark.parametrize(
    "domain",
    ["localhost", "127.0.0.1", "*.example.com", "https://example.com", "a.es\n{}"],
)
def test_invalid_domains(domain: str) -> None:
    with pytest.raises(ValueError):
        render_caddyfile(domain, 8000, (PublicRoute("/webhook", ("POST",)),))


@pytest.mark.parametrize("path", ["/", "/ingest/*", "/../admin", "/foo?x=1", "/x\n"])
def test_wildcards_and_injected_routes_are_rejected(path: str) -> None:
    with pytest.raises(ValueError):
        render_caddyfile("orders.example.com", 8000, (PublicRoute(path, ("POST",)),))


def test_demo_and_no_public_routes_are_rejected() -> None:
    with pytest.raises(ValueError):
        public_routes(Settings(), [])
    routes = public_routes(
        Settings(demo=False, json_sources='{"mail":"MAIL_SECRET"}'), []
    )
    assert not routes
    with pytest.raises(ValueError):
        render_caddyfile("orders.example.com", 8000, routes)
