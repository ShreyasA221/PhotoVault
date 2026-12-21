"""The library picker shown when the app starts without ``--library``."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from photolib.core.db import Library
from photolib.core.lock import LibraryBusy, LibraryLock
from photolib.ui.library_list import NAME_KEY, LibraryList, is_library


def _local(location: str) -> Path | None:
    path = QUrl(location).toLocalFile() if location.startswith("file:") else location
    return Path(path) if path else None


class PickerController(QObject):
    changed = Signal()
    chosen = Signal(str)  # the library folder to open

    def __init__(self, libraries: LibraryList, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._list = libraries
        self._rows: list[dict] = []
        self._error = ""
        self.choice: Path | None = None
        self.refresh()

    @Slot()
    def refresh(self) -> None:
        self._rows = [
            {
                "path": str(k.path),
                "name": k.name,
                "available": k.available,
                "detail": (f"{k.items:,} items" if k.available else "Folder not found")
                          + (f" · opened {k.opened[:10]}" if k.opened else ""),
            }
            for k in self._list.entries()
        ]
        self.changed.emit()

    def _get_rows(self) -> list:
        return self._rows

    libraries = Property("QVariantList", _get_rows, notify=changed)

    def _get_error(self) -> str:
        return self._error

    error = Property(str, _get_error, notify=changed)

    def _fail(self, text: str) -> str:
        self._error = text
        self.changed.emit()
        return text

    @Slot(str, result=str)
    def open(self, path: str) -> str:
        folder = Path(path)
        if not is_library(folder):
            return self._fail(f"{folder} is not a photo library (no {folder.name}\\.photoapp\\library.db).")
        try:  # a library open in another window can't be opened twice
            LibraryLock(folder).acquire().release()
        except LibraryBusy:
            return self._fail(f"{self._name(folder)} is already open in another window.")
        self._error = ""
        self.choice = folder
        self.chosen.emit(str(folder))
        return ""

    @Slot(str, result=str)
    def addExisting(self, location: str) -> str:
        folder = _local(location)
        if not folder or not is_library(folder):
            return self._fail("That folder is not a photo library. Use New library to make one there.")
        self._list.add(folder)
        self._error = ""
        self.refresh()
        return ""

    @Slot(str, str, result=str)
    def create(self, location: str, name: str) -> str:
        """Make a new, empty library in ``location`` (an existing folder) named ``name``."""
        folder = _local(location)
        if not folder or not folder.is_dir():
            return self._fail("Choose an existing folder for the new library.")
        if not is_library(folder):
            Library.open(folder).close()  # creates Library\, .photoapp\ and the database; moves nothing
        self._list.add(folder)
        if name.strip():  # also for a folder that already was a library
            return self.rename(str(folder), name)
        self._error = ""
        self.refresh()
        return ""

    @Slot(str, str, result=str)
    def rename(self, path: str, name: str) -> str:
        folder = Path(path)
        if not name.strip():
            return self._fail("A library needs a name.")
        try:
            with LibraryLock(folder):
                lib = Library.open(folder)
                try:
                    lib.set_setting(NAME_KEY, name.strip())
                finally:
                    lib.close()
        except LibraryBusy:
            return self._fail("Close the window that has this library open, then rename it.")
        self._error = ""
        self.refresh()
        return ""

    @Slot(str)
    def forget(self, path: str) -> None:
        """Take a library off the list. Its folder and every file in it stay as they are."""
        self._list.remove(Path(path))
        self.refresh()

    @staticmethod
    def _name(folder: Path) -> str:
        from photolib.ui.library_list import read_info

        return read_info(folder)[0]
