"""Start the local service with bounded operational logs and no raw access log."""

import argparse
from copy import deepcopy

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from app.security import private_file
from app.settings import Settings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    settings = Settings.from_env()
    folder = settings.data / "logs"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    private_file(folder / "operations.log")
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
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host="127.0.0.1",
        port=args.port,
        access_log=False,
        log_config=config,
    )


if __name__ == "__main__":
    main()
