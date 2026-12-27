"""Per-user single-instance lock for the scanner daemon."""

from __future__ import annotations

import fcntl
import os
import tempfile
from pathlib import Path

from gnome_auto_scanner.paths import APP_NAME


class InstanceLockError(RuntimeError):
    """Raised when another gnome-auto-scanner instance already holds the lock."""


def runtime_dir() -> Path:
    raw = os.environ.get("XDG_RUNTIME_DIR")
    if raw:
        return Path(raw)
    return Path(tempfile.gettempdir()) / f"{APP_NAME}-{os.getuid()}"


def lock_path() -> Path:
    return runtime_dir() / f"{APP_NAME}.lock"


class InstanceLock:
    """Exclusive flock that the kernel releases if the process exits or crashes."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or lock_path()
        self._fh = None

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+", encoding="utf-8")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            handle.close()
            raise InstanceLockError(
                "gnome-auto-scanner is already running for this user"
            ) from exc
        handle.seek(0)
        handle.truncate()
        handle.write(f"{os.getpid()}\n")
        handle.flush()
        self._fh = handle

    def release(self) -> None:
        handle = self._fh
        if handle is None:
            return
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()
            self._fh = None

    def __enter__(self) -> InstanceLock:
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()
