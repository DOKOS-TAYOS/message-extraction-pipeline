"""Lifecycle for a user-owned loopback service, separate from Windows startup tasks."""

import os
import socket
import threading
from pathlib import Path

import uvicorn

from app.desktop_state import INGRESS_KEY, DesktopState
from app.main import create_app
from app.security import private_file
from scripts.demo import create_examples


class DesktopService:
    def __init__(self, directory: Path, mapping: Path, port: int = 8765) -> None:
        self.directory = directory
        self.mapping = mapping
        self.port = port
        self.server: uvicorn.Server | None = None
        self.thread: threading.Thread | None = None
        self.address = ""
        self.error = ""
        self.active_mode = ""
        self.active_profile = ""

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    @property
    def ready(self) -> bool:
        return self.running and self.server is not None and self.server.started

    def start(self, state: DesktopState) -> None:
        if self.running:
            raise ValueError("The desktop service is already running.")
        self.error = ""
        settings = state.settings(self.directory, self.mapping)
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
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        previous = os.environ.get(INGRESS_KEY)
        try:
            if os.name == "nt":
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(("127.0.0.1", self.port))
            # The existing authenticated JSON source contract reads its HMAC
            # secret from the environment, but inference keys never go there.
            os.environ[INGRESS_KEY] = state.ingress_secret
            app = create_app(settings)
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
                    port=listener.getsockname()[1],
                    proxy_headers=False,
                    access_log=False,
                    log_config=logging,
                    timeout_graceful_shutdown=15,
                )
            )
            self.server = server
            self.active_mode = state.mode
            self.active_profile = state.profiles.active
            self.address = f"http://127.0.0.1:{listener.getsockname()[1]}"

            def run() -> None:
                try:
                    server.run(sockets=[listener])
                    if not server.started and not server.should_exit:
                        self.error = "The desktop service could not start."
                except (Exception, SystemExit):
                    self.error = "The desktop service stopped unexpectedly."
                finally:
                    listener.close()
                    if previous is None:
                        os.environ.pop(INGRESS_KEY, None)
                    else:
                        os.environ[INGRESS_KEY] = previous

            self.thread = threading.Thread(target=run, name="desktop-service")
            self.thread.start()
        except BaseException:
            listener.close()
            if previous is None:
                os.environ.pop(INGRESS_KEY, None)
            else:
                os.environ[INGRESS_KEY] = previous
            raise

    def stop(self) -> None:
        if self.server is not None and self.running:
            self.server.should_exit = True
