"""Opt-in compatibility checks with real loopback servers and synthetic requests."""

import os
import socket
import ssl
import subprocess
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator, Literal

import httpx
import pytest
from pydantic import BaseModel

from app.providers import LlamaCppProvider, StructuredRequest
from deployment.caddy_config import PublicRoute, render_caddyfile


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


@contextmanager
def local_process(command: list[str], log: Path) -> Iterator[subprocess.Popen[bytes]]:
    with log.open("wb") as stream:
        process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT)
        try:
            yield process
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)


def wait_for_http(
    client: httpx.Client, url: str, process: subprocess.Popen[bytes], log: Path
) -> None:
    deadline = time.monotonic() + 20
    while process.poll() is None and time.monotonic() < deadline:
        try:
            if client.get(url).status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.2)
    pytest.fail(
        f"Server exit code {process.poll()}\n"
        + log.read_text(encoding="utf-8", errors="replace")
    )


class SyntheticUpstream(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"synthetic upstream")

    do_POST = do_GET

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.mark.skipif(not os.getenv("MEP_TEST_CADDY"), reason="Set MEP_TEST_CADDY")
def test_real_caddy_https_isolation(tmp_path: Path) -> None:
    binary = os.environ["MEP_TEST_CADDY"]
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), SyntheticUpstream)
    thread = threading.Thread(target=upstream.serve_forever)
    thread.start()
    try:
        root = tmp_path / "proxy storage"
        config = tmp_path / "Caddyfile"
        rendered = render_caddyfile(
            "orders.example.com",
            upstream.server_port,
            (
                PublicRoute("/webhook", ("GET", "POST")),
                PublicRoute("/ingest/remote", ("POST",)),
            ),
            storage=root.as_posix(),
        )
        config.write_text(rendered, encoding="utf-8")
        subprocess.run(
            [binary, "validate", "--config", str(config), "--adapter", "caddyfile"],
            check=True,
            timeout=15,
        )
        port = free_port()
        config.write_text(
            rendered.replace(
                "    admin off\n",
                "    admin off\n    default_bind 127.0.0.1\n"
                "    auto_https disable_redirects\n    local_certs\n    skip_install_trust\n",
            ).replace("orders.example.com {", f"https://localhost:{port} {{"),
            encoding="utf-8",
        )
        url = f"https://localhost:{port}"
        log = tmp_path / "caddy-console.log"
        with local_process([binary, "run", "--config", str(config)], log) as process:
            with httpx.Client(verify=False, timeout=1, trust_env=False) as probe:
                wait_for_http(probe, url + "/webhook", process, log)
            ca = root / "pki" / "authorities" / "local" / "root.crt"
            with httpx.Client(
                verify=ssl.create_default_context(cafile=str(ca)), trust_env=False
            ) as client:
                accepted = client.get(url + "/webhook?hub.challenge=synthetic")
                assert accepted.text == "synthetic upstream"
                assert (
                    accepted.headers["strict-transport-security"] == "max-age=31536000"
                )
                assert client.post(url + "/ingest/remote").text == accepted.text
                for path in (
                    "/",
                    "/api/v1/orders",
                    "/status",
                    "/ready",
                    "/config",
                    "/metrics",
                    "/webhook/",
                ):
                    assert client.get(url + path).status_code == 404, path
                assert client.post(url + "/ingest/local").status_code == 404
                assert client.get(url + "/ingest/remote").status_code == 404
                assert client.put(url + "/webhook").status_code == 404
    finally:
        upstream.shutdown()
        thread.join(timeout=5)
        upstream.server_close()


class SyntheticSchema(BaseModel):
    answer: Literal["ok"]


@pytest.mark.skipif(
    not (os.getenv("MEP_TEST_LLAMA") and os.getenv("MEP_TEST_GGUF")),
    reason="Set MEP_TEST_LLAMA and MEP_TEST_GGUF",
)
def test_real_llama_server_structured_output(tmp_path: Path) -> None:
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    log = tmp_path / "llama-console.log"
    template = tmp_path / "synthetic-template.jinja"
    template.write_text(
        "{% for message in messages %}{{ message.content }}\n{% endfor %}",
        encoding="utf-8",
    )
    command = [
        os.environ["MEP_TEST_LLAMA"],
        "--model",
        os.environ["MEP_TEST_GGUF"],
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--alias",
        "synthetic",
        "--chat-template-file",
        str(template),
        "--ctx-size",
        "128",
        "--threads",
        "2",
        "--parallel",
        "1",
        "--temp",
        "0",
    ]
    with (
        local_process(command, log) as process,
        httpx.Client(timeout=5, trust_env=False) as client,
    ):
        wait_for_http(client, base + "/health", process, log)
        provider = LlamaCppProvider(client, base + "/v1", "", 64)
        result, usage = provider.generate(
            "synthetic",
            StructuredRequest("JSON", {}, SyntheticSchema, "synthetic"),
        )
        assert result == SyntheticSchema(answer="ok")
        assert usage["output_tokens"] > 0
