"""One program at a time per library (app window or command line).

Two imports or syncs running against the same library could pick the same file names and
step on each other's moves. The app and every CLI command hold an OS file lock on
``.photoapp\\library.lock`` while they run. The operating system drops the lock when the
process ends, even after a crash or power cut, so a stale lock never blocks the next start.
"""

from __future__ import annotations

import sys
from pathlib import Path

from photolib.core.config import APP_DIR

LOCK_NAME = "library.lock"


class LibraryBusy(Exception):
    def __init__(self, root: Path) -> None:
        super().__init__(
            f"The library {root} is already open in another Photo Library window or command. "
            "Close it first, then try again.")
        self.root = root


class LibraryLock:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()
        self.path = self.root / APP_DIR / LOCK_NAME
        self._fh = None

    def acquire(self) -> LibraryLock:
        """Take the lock or raise LibraryBusy. Never waits."""
        if self._fh is not None:
            return self
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")  # noqa: SIM115 - held open for the life of the lock
        try:
            if sys.platform == "win32":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            raise LibraryBusy(self.root) from None
        self._fh = fh
        return self

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        finally:
            self._fh.close()  # closing also drops the lock
            self._fh = None

    @property
    def held(self) -> bool:
        return self._fh is not None

    def __enter__(self) -> LibraryLock:
        return self.acquire()

    def __exit__(self, *exc: object) -> None:
        self.release()

    def __del__(self) -> None:  # pragma: no cover - best effort
        try:
            self.release()
        except Exception:  # noqa: BLE001
            pass
