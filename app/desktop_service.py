"""Lifecycle for a user-owned loopback service, separate from Windows startup tasks."""

import os
import socket
import threading
from pathlib import Path

import uvicorn
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.data_scope import validate_scoped_settings
from app.desktop_state import INGRESS_KEY, DesktopState
from app.main import create_app
from app.security import private_file
from scripts.demo import create_examples

PANEL_PORT = 8765
WEBHOOK_PORT = 8766


class DesktopPortGate:
    """Fail closed by actual TCP listener, never a request-controlled header."""

    def __init__(self, app: ASGIApp, panel_port: int, webhook_port: int | None) -> None:
        self.app = app
        self.panel_port = panel_port
        self.webhook_port = webhook_port

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            return
        server = scope.get("server")
        # Uvicorn derives this from getsockname; proxy_headers is disabled.
        if server == ("127.0.0.1", self.panel_port):
            if scope.get("path") != "/webhook":
                await self.app(scope, receive, send)
                return
        elif self.webhook_port is not None and server == (
            "127.0.0.1",
            self.webhook_port,
        ):
            if (
                scope.get("path") == "/webhook"
                and scope.get("raw_path") == b"/webhook"
                and scope.get("method") in ("GET", "POST")
            ):
                await self.app(scope, receive, send)
                return
        await PlainTextResponse("Not Found", status_code=404)(scope, receive, send)


def _listener(port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", port))
        return listener
    except BaseException:
        listener.close()
        raise


class DesktopService:
    def __init__(
        self,
        directory: Path,
        mapping: Path,
        port: int = PANEL_PORT,
        webhook_port: int = WEBHOOK_PORT,
        *,
        local_only: bool = False,
        connected_pilot: bool = False,
    ) -> None:
        self.directory = directory
        self.mapping = mapping
        self.port = port
        self.webhook_port = webhook_port
        if local_only and connected_pilot:
            raise ValueError("Choose only one restricted desktop variant.")
        self.local_only = local_only
        self.connected_pilot = connected_pilot
        self.server: uvicorn.Server | None = None
        self.thread: threading.Thread | None = None
        self.address = ""
        self.webhook_address = ""
        self.error = ""
        self.active_mode = ""
        self.active_profile = ""
        self.active_model = ""
        self.active_audio = ""

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    @property
    def ready(self) -> bool:
        return self.running and self.server is not None and self.server.started

    def start(self, state: DesktopState, *, allow_remote: bool = False) -> None:
        if self.running:
            raise ValueError("The desktop service is already running.")
        if self.local_only:
            state.require_keyless_local()
        self.error = ""
        self.webhook_address = ""
        settings = state.settings(
            self.directory, self.mapping, connected_pilot=self.connected_pilot
        )
        if self.connected_pilot and not settings.demo:
            if settings.ai_provider == "openai" and not allow_remote:
                raise ValueError(
                    "Connected OpenAI sources require explicit authorization."
                )
            validate_scoped_settings(settings)
        if settings.demo:
            create_examples(settings.data)
        else:
            settings.data.mkdir(parents=True, exist_ok=True)
            if not all(
                (settings.data / name).is_file()
                for name in ("catalog.xlsx", "template.xlsx")
            ):
                raise ValueError(
                    "Add your catalog.xlsx and template.xlsx to connected data."
                )
        listeners = []
        previous = os.environ.get(INGRESS_KEY)
        try:
            listeners.append(_listener(self.port))
            panel_port = listeners[0].getsockname()[1]
            webhook_port = None
            if not settings.demo and state.whatsapp and state.whatsapp.enabled:
                listeners.append(_listener(self.webhook_port))
                webhook_port = listeners[1].getsockname()[1]
            # The existing authenticated JSON source contract reads its HMAC
            # secret from the environment, but inference and Meta keys do not.
            os.environ[INGRESS_KEY] = state.ingress_secret
            app = DesktopPortGate(create_app(settings), panel_port, webhook_port)
            logs = settings.data / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            private_file(logs / "desktop.log")
            for number in range(1, 4):
                private_file(logs / f"desktop.log.{number}", create=False)
            logging = {
                "version": 1,
                "disable_existing_loggers": False,
                "formatters": {"standard": {"format": "%(levelname)s %(message)s"}},
                "handlers": {
                    "desktop": {
                        "class": "logging.handlers.RotatingFileHandler",
                        "filename": str(logs / "desktop.log"),
                        "encoding": "utf-8",
                        "maxBytes": 5_000_000,
                        "backupCount": 3,
                        "formatter": "standard",
                    }
                },
                "loggers": {
                    "uvicorn": {
                        "handlers": ["desktop"],
                        "level": "INFO",
                        "propagate": False,
                    },
                    "uvicorn.error": {"handlers": [], "propagate": True},
                    "uvicorn.access": {"handlers": [], "propagate": False},
                },
            }
            server = uvicorn.Server(
                uvicorn.Config(
                    app,
                    host="127.0.0.1",
                    port=panel_port,
                    proxy_headers=False,
                    access_log=False,
                    ws="none",
                    log_config=logging,
                    timeout_graceful_shutdown=15,
                )
            )
            self.server = server
            self.active_mode = state.mode
            self.active_profile = state.profiles.active
            self.active_model = f"{settings.ai_provider}: {settings.model}"
            self.active_audio = (
                ("Nube" if settings.audio_allow_cloud else "Local")
                + f" ({settings.audio_engine})"
                if settings.whatsapp_audio_sources != "[]"
                else "Desactivado"
            )
            self.address = f"http://127.0.0.1:{panel_port}"
            if webhook_port is not None:
                self.webhook_address = f"http://127.0.0.1:{webhook_port}"

            def release() -> None:
                for listener in listeners:
                    listener.close()
                if previous is None:
                    os.environ.pop(INGRESS_KEY, None)
                else:
                    os.environ[INGRESS_KEY] = previous
                self.webhook_address = ""

            def run() -> None:
                try:
                    server.run(sockets=listeners)
                    if not server.started and not server.should_exit:
                        self.error = "The desktop service could not start."
                except (Exception, SystemExit):
                    self.error = "The desktop service stopped unexpectedly."
                finally:
                    release()

            self.thread = threading.Thread(target=run, name="desktop-service")
            self.thread.start()
        except BaseException:
            for listener in listeners:
                listener.close()
            if previous is None:
                os.environ.pop(INGRESS_KEY, None)
            else:
                os.environ[INGRESS_KEY] = previous
            self.webhook_address = ""
            raise

    def stop(self) -> None:
        if self.server is not None and self.running:
            self.server.should_exit = True
