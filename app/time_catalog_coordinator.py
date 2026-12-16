"""Single-process catalog publication and authorization boundary."""

import os
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from app.time_catalog_snapshot import CatalogSnapshot, load_time_snapshot

_FINGERPRINT = re.compile(r"[0-9a-f]{64}")


class CatalogCoordinator:
    """Serialize trusted publication and operations in one service process."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._lock = Lock()

    def _pointer(self) -> str | None:
        try:
            with (self.root / "current").open("rb") as stream:
                raw = stream.read(66)
        except FileNotFoundError:
            return None
        value = raw.decode("ascii")
        if not value.endswith("\n") or not _FINGERPRINT.fullmatch(value[:-1]):
            raise ValueError("Invalid catalog pointer.")
        return value[:-1]

    def _load(self, fingerprint: str) -> CatalogSnapshot:
        if not _FINGERPRINT.fullmatch(fingerprint):
            raise ValueError("Invalid catalog fingerprint.")
        directory = self.root / fingerprint
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError("Missing or invalid catalog generation.")
        snapshot = load_time_snapshot(directory)
        if snapshot.fingerprint != fingerprint:
            raise ValueError("Catalog generation fingerprint mismatch.")
        return snapshot

    @contextmanager
    def current(self, expected: str | None = None) -> Iterator[CatalogSnapshot]:
        """Hold publication lock through authorization and the entire operation."""
        with self._lock:
            fingerprint = self._pointer()
            if fingerprint is None:
                raise ValueError("No published catalog.")
            if expected is not None and expected != fingerprint:
                raise ValueError("Stale catalog generation.")
            yield self._load(fingerprint)

    def publish(self, fingerprint: str, *, expected: str | None) -> None:
        """Trusted local caller selects a prepared, immutable generation."""
        with self._lock:
            if self._pointer() != expected:
                raise ValueError("Stale catalog generation.")
            self._load(fingerprint)
            fd, name = tempfile.mkstemp(prefix=".current-", dir=self.root)
            temporary = Path(name)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write((fingerprint + "\n").encode("ascii"))
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, self.root / "current")
            finally:
                temporary.unlink(missing_ok=True)
