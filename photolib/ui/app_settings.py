"""App-level actions that go beyond the open library: switching to another library."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, QProcess, QSettings, Slot

LIBRARY_KEY = "library_root"

Launcher = Callable[[str, list[str], str], bool]  # program, arguments, working folder


def picker_command() -> tuple[str, list[str], str]:
    """How to start the app so that it shows the library picker (no --library)."""
    if getattr(sys, "frozen", False):  # PyInstaller build: PhotoLibrary.exe
        return sys.executable, [], str(Path(sys.executable).parent)
    return sys.executable, ["-m", "photolib.ui.main"], str(Path(__file__).resolve().parents[2])


def _start_detached(program: str, args: list[str], cwd: str) -> bool:
    ok, _pid = QProcess.startDetached(program, args, cwd)
    return ok


class AppSettings(QObject):
    def __init__(self, current_root: Path, settings: QSettings | None = None, parent: QObject | None = None,
                 launcher: Launcher | None = None) -> None:
        super().__init__(parent)
        self._current = Path(current_root)
        self._settings = settings or QSettings()
        self._launch = launcher or _start_detached

    @Slot(result=str)
    def switchLibrary(self) -> str:
        """Start a new window showing the library picker, then close this one. Returns an error or ""."""
        program, args, cwd = picker_command()
        if not self._launch(program, args, cwd):
            return "Could not start the app again. Close it and start it from its shortcut."
        QCoreApplication.quit()  # the normal shutdown: running work stops, the library lock is released
        return ""
