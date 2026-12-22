"""App-level actions that go beyond the open library: switching to another library."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, Slot


class AppSettings(QObject):
    def __init__(self, current_root: Path, settings: object = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._current = Path(current_root)
        self.switch_requested = False

    @Slot()
    def switchLibrary(self) -> None:
        """Close this library and show the library picker (in the same app)."""
        self.switch_requested = True
        QCoreApplication.quit()  # the normal shutdown: running work stops, the library lock is released
