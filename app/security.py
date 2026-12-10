"""Small, bounded security controls for the single-process application."""

import os
import stat
import time
from collections import OrderedDict
from pathlib import Path


class WindowLimit:
    """Fixed-window per-peer counters; bounded memory, no external service."""

    def __init__(self, limit: int, seconds: int = 60, capacity: int = 1024) -> None:
        self.limit = limit
        self.seconds = seconds
        self.capacity = capacity
        self.entries: OrderedDict[str, tuple[float, int]] = OrderedDict()

    def remaining_wait(self, key: str, *, pending: int = 0) -> int:
        if not self.limit:
            return 0
        now = time.monotonic()
        entry = self.entries.get(key)
        if entry is None or now >= entry[0]:
            return 1 if pending >= self.limit else 0
        if entry[1] >= self.limit:
            return max(1, int(entry[0] - now) + 1)
        return 1 if entry[1] + pending >= self.limit else 0

    def record(self, key: str) -> None:
        if not self.limit:
            return
        now = time.monotonic()
        end, count = self.entries.get(key, (0.0, 0))
        if now >= end:
            end, count = now + self.seconds, 0
        self.entries[key] = (end, count + 1)
        self.entries.move_to_end(key)
        if len(self.entries) > self.capacity:
            self.entries.popitem(last=False)


def private_file(path: Path, *, create: bool = True) -> None:
    """Create an app-owned file privately, or tighten an existing POSIX file."""
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        if not create:
            return
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    else:
        if not stat.S_ISREG(mode):
            raise ValueError("Expected a regular application data file.")
        # Avoid opening already-private SQLite files: closing another descriptor
        # can interfere with process-associated POSIX record locks.
        if os.name != "posix" or stat.S_IMODE(mode) == 0o600:
            return
        flags = os.O_RDONLY
    if os.name == "posix":
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags, 0o600)
    except FileNotFoundError:
        if not create:
            return
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Expected a regular application data file.")
        if os.name == "posix":
            os.fchmod(fd, 0o600)
    finally:
        os.close(fd)


class InferenceBudgetExceeded(Exception):
    """The configured local inference guard did not reserve a call."""
