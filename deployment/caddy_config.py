"""Render an exact public route allowlist for a loopback web application."""

import re
from dataclasses import dataclass

_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_PATH = re.compile(r"/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*")
_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})


@dataclass(frozen=True)
class PublicRoute:
    path: str
    methods: tuple[str, ...]


def validate_domain(domain: str) -> str:
    """Only DNS names, never URLs, wildcards, IP literals or Caddy syntax."""
    domain = domain.lower()
    labels = domain.split(".")
    if (
        len(domain) > 253
        or len(labels) < 2
        or labels[-1].isdigit()
        or not all(_LABEL.fullmatch(label) for label in labels)
    ):
        raise ValueError("Use a public fully qualified DNS name (ASCII or punycode).")
    return domain


def render_caddyfile(
    domain: str, port: int, routes: tuple[PublicRoute, ...], *, storage: str = ""
) -> str:
    domain = validate_domain(domain)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid local application port.")
    if not routes or len({route.path for route in routes}) != len(routes):
        raise ValueError("Supply unique, explicit public routes.")
    lines = ["{", "    admin off", "    persist_config off"]
    if storage:
        if any(char in storage for char in '"`{}$\\\r\n'):
            raise ValueError("Unsupported Caddy storage path.")
        lines.extend(
            [
                f'    storage file_system "{storage}"',
                "    log {",
                f'        output file "{storage}/caddy.log"',
                "    }",
            ]
        )
    lines.extend(
        [
            "}",
            "",
            f"{domain} {{",
            '    header Strict-Transport-Security "max-age=31536000"',
            "    request_body {",
            "        max_size 1MB",
            "    }",
        ]
    )
    for index, route in enumerate(routes):
        if (
            not _PATH.fullmatch(route.path)
            or not route.methods
            or not set(route.methods) <= _METHODS
        ):
            raise ValueError("Public routes require exact paths and explicit methods.")
        name = f"@public{index}"
        lines.extend(
            [
                f"    {name} {{",
                f"        path {route.path}",
                f"        method {' '.join(route.methods)}",
                "    }",
                f"    handle {name} {{",
                f"        reverse_proxy 127.0.0.1:{port}",
                "    }",
            ]
        )
    lines.extend(["    handle {", '        respond "Not Found" 404', "    }", "}", ""])
    return "\n".join(lines)
