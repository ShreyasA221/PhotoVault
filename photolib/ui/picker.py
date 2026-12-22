"""The library picker: the libraries in the collection folder, and New library."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Property, QObject, QSettings, Signal, Slot

from photolib.core.backup import human_size
from photolib.core.lock import LibraryBusy, LibraryLock
from photolib.ui.collection import Collection, is_library, is_backup_copy, settings_store

LAST_KEY = "last_library"


class PickerController(QObject):
    changed = Signal()
    chosen = Signal(str)  # the library folder to open

    def __init__(self, collection: Collection, settings: QSettings | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._c = collection
        # PhotosLibrary.ini in the collection folder (beside PhotosLibrary.exe), so the folder
        # carries everything with it
        self._settings = settings if settings is not None else settings_store(collection.root)
        self._rows: list[dict] = []
        self._error = ""
        self.choice: Path | None = None
        self.refresh()

    @Slot()
    def refresh(self) -> None:
        last = str(self._settings.value(LAST_KEY, "") or "")  # a folder name: drive letters may change
        self._rows = [
            {
                "path": str(lib.path),
                "name": lib.name,
                "backupCopy": lib.backup_copy,
                "last": lib.name == last,
                "photos": f"{lib.photos:,}" if lib.counts else "–",
                "videos": f"{lib.videos:,}" if lib.counts else "–",
                "photoSize": human_size(lib.photo_bytes) if lib.counts else "",
                "videoSize": human_size(lib.video_bytes) if lib.counts else "",
                "detail": "Backup copy · view only" if lib.backup_copy
                          else ("" if lib.counts else "Its database can't be read"),
            }
            for lib in self._c.libraries()
        ]
        self.changed.emit()

    def _get_rows(self) -> list:
        return self._rows

    libraries = Property("QVariantList", _get_rows, notify=changed)

    def _get_root(self) -> str:
        return str(self._c.root)

    collectionRoot = Property(str, _get_root, constant=True)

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
            return self._fail(f"{folder.name} is not a photo library.")
        try:  # a library open in another window can't be opened twice
            LibraryLock(folder).acquire().release()
        except LibraryBusy:
            return self._fail(f"{folder.name} is already open in another window.")
        self._error = ""
        if not is_backup_copy(folder):  # a backup drive is only read
            self._settings.setValue(LAST_KEY, folder.name)
            self._settings.sync()
        self.choice = folder
        self.chosen.emit(str(folder))
        return ""

    @Slot(str, result=str)
    def create(self, name: str) -> str:
        try:
            folder = self._c.create(name)
        except (ValueError, OSError) as exc:
            return self._fail(str(exc))
        self._error = ""
        self.refresh()
        return ""
