"""App-level settings kept outside the library (which library to open), via QSettings."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Property, QObject, QSettings, QUrl, Signal, Slot

LIBRARY_KEY = "library_root"


class AppSettings(QObject):
    changed = Signal()

    def __init__(self, current_root: Path, settings: QSettings | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._current = Path(current_root)
        self._settings = settings or QSettings()
        self._next: Path | None = None

    def _get_restart(self) -> bool:
        return self._next is not None and self._next != self._current

    restartNeeded = Property(bool, _get_restart, notify=changed)

    def _get_next(self) -> str:
        return str(self._next) if self._next else ""

    nextLibrary = Property(str, _get_next, notify=changed)

    @Slot(str, result=str)
    def chooseLibrary(self, location: str) -> str:
        """Open another library folder next time the app starts. Returns an error or ""."""
        path = QUrl(location).toLocalFile() if location.startswith("file:") else location
        if not path or not Path(path).is_dir():
            return "Choose an existing folder."
        self._next = Path(path).resolve()
        self._settings.setValue(LIBRARY_KEY, str(self._next))
        self.changed.emit()
        return ""
