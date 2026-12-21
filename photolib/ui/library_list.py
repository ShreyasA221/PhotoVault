"""The libraries this computer knows about, for the picker shown when the app starts.

Only the list of folders lives in the app settings (QSettings). Everything about a library,
its display name included, is stored in that library's own database, so each library keeps
its own settings wherever its folder goes.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSettings

from photolib.core.config import APP_DIR, DB_NAME

LIST_KEY = "libraries"  # JSON: [{"path": ..., "opened": ISO time or ""}]
LAST_KEY = "library_root"  # the library opened last (older versions only kept this)
NAME_KEY = "library_name"  # in the library's own settings table


@dataclass(frozen=True)
class KnownLibrary:
    path: Path
    name: str
    items: int | None  # None: the folder is missing or not readable
    opened: str  # ISO time of the last open, "" if never

    @property
    def available(self) -> bool:
        return self.items is not None


def is_library(folder: Path) -> bool:
    return (Path(folder) / APP_DIR / DB_NAME).is_file()


def read_info(folder: Path) -> tuple[str, int | None]:
    """(display name, item count) read without opening the library for writing, so it works
    while another window has it open. Name defaults to the folder name."""
    folder = Path(folder)
    db = folder / APP_DIR / DB_NAME
    if not db.is_file():
        return folder.name, None
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=2)) as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (NAME_KEY,)).fetchone()
            count = conn.execute(
                "SELECT COUNT(*) FROM items WHERE deleted_at IS NULL AND id NOT IN "
                "(SELECT paired_raw_id FROM items WHERE paired_raw_id IS NOT NULL)"
            ).fetchone()[0]
    except sqlite3.Error:
        return folder.name, None
    return (row[0] if row and row[0] else folder.name), count


class LibraryList:
    def __init__(self, settings: QSettings | None = None) -> None:
        self._s = settings or QSettings()

    def _load(self) -> list[dict]:
        try:
            data = json.loads(str(self._s.value(LIST_KEY, "[]") or "[]"))
        except ValueError:
            data = []
        entries = [e for e in data if isinstance(e, dict) and isinstance(e.get("path"), str)]
        last = self._s.value(LAST_KEY)
        if not entries and last:  # first run after the upgrade: keep the library used so far
            entries = [{"path": str(last), "opened": ""}]
        return entries

    def _save(self, entries: list[dict]) -> None:
        self._s.setValue(LIST_KEY, json.dumps(entries))
        self._s.sync()

    @staticmethod
    def _key(path: Path | str) -> str:
        return str(Path(path).resolve()).casefold()

    def paths(self) -> list[Path]:
        return [Path(e["path"]) for e in self._load()]

    def entries(self) -> list[KnownLibrary]:
        """Most recently opened first."""
        out = []
        for e in sorted(self._load(), key=lambda e: e.get("opened") or "", reverse=True):
            name, items = read_info(Path(e["path"]))
            out.append(KnownLibrary(Path(e["path"]), name, items, e.get("opened") or ""))
        return out

    def add(self, path: Path) -> None:
        entries = self._load()
        if self._key(path) not in {self._key(e["path"]) for e in entries}:
            entries.append({"path": str(Path(path).resolve()), "opened": ""})
            self._save(entries)

    def remove(self, path: Path) -> None:
        """Forget a library (its folder and files are not touched)."""
        self._save([e for e in self._load() if self._key(e["path"]) != self._key(path)])

    def opened(self, path: Path) -> None:
        self.add(path)
        entries = self._load()
        for e in entries:
            if self._key(e["path"]) == self._key(path):
                e["opened"] = datetime.now().isoformat(timespec="seconds")
        self._save(entries)
        self._s.setValue(LAST_KEY, str(Path(path).resolve()))
