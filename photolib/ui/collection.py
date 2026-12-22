"""The collection folder: the program and the libraries side by side.

    PhotosLibrary\\              (the collection; the same tree on each backup drive)
      PhotosLibrary.exe
      _app\\
      Home\\                     a library
      Prajakta Mobile\\          another library

A library is any folder in it holding ``.photoapp\\library.db``; its folder name is its name.

Nothing is kept outside it: no registry entries, no environment variables. The few app-wide
settings (which library was opened last) are in ``PhotosLibrary.ini`` next to the program;
everything about a library is in its own database.
"""

from __future__ import annotations

import re
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from photolib.core.config import APP_DIR, DB_NAME
from photolib.core.db import Library, is_backup_copy

SETTINGS_FILE = "PhotosLibrary.ini"  # app-wide settings, next to PhotosLibrary.exe
SETTINGS_KEY = "collection_root"  # only used when running from source (no PhotosLibrary.exe)
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_NOT_LIBRARIES = {"_app"}


@dataclass(frozen=True)
class LibraryInfo:
    path: Path
    counts: tuple[int, int, int, int] | None  # (photos, videos, photo bytes, video bytes); None: unreadable
    backup_copy: bool  # a copy on a backup drive: view only

    @property
    def photos(self) -> int | None:
        return self.counts[0] if self.counts else None

    @property
    def videos(self) -> int | None:
        return self.counts[1] if self.counts else None

    @property
    def photo_bytes(self) -> int | None:
        return self.counts[2] if self.counts else None

    @property
    def video_bytes(self) -> int | None:
        return self.counts[3] if self.counts else None

    @property
    def name(self) -> str:
        return self.path.name


def is_library(folder: Path) -> bool:
    return (Path(folder) / APP_DIR / DB_NAME).is_file()


def media_counts(folder: Path) -> tuple[int, int, int, int] | None:
    """(photos, videos, photo bytes, video bytes) as the timeline counts them (a RAW + JPG pair is
    one photo, its size both files' together). Read without
    opening the library for writing, so it works while another window has it open."""
    db = Path(folder) / APP_DIR / DB_NAME
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=2)) as conn:
            photos, videos = conn.execute(
                "SELECT COALESCE(SUM(kind != 'video'), 0), COALESCE(SUM(kind = 'video'), 0) FROM items "
                "WHERE deleted_at IS NULL AND id NOT IN "
                "(SELECT paired_raw_id FROM items WHERE paired_raw_id IS NOT NULL)"
            ).fetchone()
            photo_bytes, video_bytes = conn.execute(
                "SELECT COALESCE(SUM(CASE WHEN kind != 'video' THEN size END), 0), "
                "COALESCE(SUM(CASE WHEN kind = 'video' THEN size END), 0) "
                "FROM items WHERE deleted_at IS NULL").fetchone()
            return int(photos), int(videos), int(photo_bytes), int(video_bytes)
    except sqlite3.Error:
        return None


def program_collection() -> Path | None:
    """The built app treats the folder it is in as the collection."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return None


def program_folder() -> Path:
    """Where the program is: the built app's own folder (the collection), or the source checkout."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def settings_store(folder: Path | None = None):
    """App-wide settings as an .ini file in ``folder`` (default: the program's folder), never the
    Windows registry."""
    from PySide6.QtCore import QSettings

    return QSettings(str(Path(folder or program_folder()) / SETTINGS_FILE), QSettings.Format.IniFormat)


def check_name(name: str) -> str:
    """"" if ``name`` can be a library (folder) name, else why not."""
    name = name.strip()
    if not name:
        return "Give the library a name."
    if _BAD_NAME.search(name) or name.endswith(".") or name.casefold() in _RESERVED:
        return 'A name can\'t contain < > : " / \\ | ? * or end with a dot.'
    if name.startswith((".", "_")):
        return "A name can't start with a dot or an underscore."
    return ""


class Collection:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()

    def libraries(self) -> list[LibraryInfo]:
        if not self.root.is_dir():
            return []
        out = []
        for d in sorted(self.root.iterdir(), key=lambda p: p.name.casefold()):
            if d.is_dir() and d.name not in _NOT_LIBRARIES and is_library(d):
                out.append(LibraryInfo(d, media_counts(d), is_backup_copy(d)))
        return out

    def create(self, name: str) -> Path:
        """A new, empty library ``<collection>\\<name>``. Raises ValueError if the name can't be used."""
        problem = check_name(name)
        if problem:
            raise ValueError(problem)
        folder = self.root / name.strip()
        if folder.exists():
            raise ValueError(f"There is already a folder called {folder.name} here.")
        folder.mkdir(parents=True)
        Library.open(folder).close()  # Photos\, Inbox\, .photoapp\ and the database; moves nothing
        return folder
