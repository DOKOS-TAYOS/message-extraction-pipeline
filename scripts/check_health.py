"""One-shot external readiness probe; no credentials or paid API calls."""

import argparse
from urllib.parse import urlsplit

import httpx


def probe(base_url: str) -> bool:
    url = urlsplit(base_url)
    if (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
        or (
            url.scheme == "http"
            and url.hostname not in {"localhost", "127.0.0.1", "::1"}
        )
    ):
        raise ValueError("Use an HTTPS base URL or loopback HTTP, without credentials.")
    try:
        response = httpx.get(
            base_url.rstrip("/") + "/ready", timeout=5, follow_redirects=False
        )
        return response.status_code == 200 and response.json() == {"status": "ready"}
    except (httpx.HTTPError, ValueError):
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url")
    args = parser.parse_args()
    try:
        ok = probe(args.base_url)
    except ValueError as exc:
        parser.error(str(exc))
    print("Ready" if ok else "Unavailable")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
