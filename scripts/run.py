"""Start the local service with bounded operational logs and no raw access log."""

import argparse
import os
import threading
from copy import deepcopy
from pathlib import Path

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from app.security import private_file
from app.settings import Settings


def main(argv: list[str] | None = None, *, stop_file: Path | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    if os.name == "posix":
        os.umask(0o077)
    settings = Settings.from_env()
    folder = settings.data / "logs"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    private_file(folder / "operations.log")
    for number in range(1, 4):
        private_file(folder / f"operations.log.{number}", create=False)
    config = deepcopy(LOGGING_CONFIG)
    config["handlers"]["operations"] = {
        "class": "logging.handlers.RotatingFileHandler",
        "filename": str(folder / "operations.log"),
        "maxBytes": 5_000_000,
        "backupCount": 3,
        "encoding": "utf-8",
        "formatter": "default",
    }
    config["loggers"]["uvicorn.error"]["handlers"] = ["operations"]
    server = uvicorn.Server(
        uvicorn.Config(
            "app.main:create_app",
            factory=True,
            host="127.0.0.1",
            port=args.port,
            access_log=False,
            log_config=config,
            timeout_graceful_shutdown=15 if stop_file else None,
        )
    )
    finished = threading.Event()

    def watch_shutdown() -> None:
        while not finished.wait(0.25):
            if stop_file is not None and stop_file.exists():
                server.should_exit = True
                return

    if stop_file is not None:
        if stop_file.exists():
            return
        threading.Thread(target=watch_shutdown, daemon=True).start()
    try:
        server.run()
    finally:
        finished.set()
    if not server.started and (stop_file is None or not stop_file.exists()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
