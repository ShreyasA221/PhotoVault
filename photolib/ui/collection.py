"""The collection folder: the program and the libraries side by side.

    PhotosLibrary\\              (the collection; the same tree on each backup drive)
      PhotosLibrary.exe
      _app\\
      Home\\                     a library
      Prajakta Mobile\\          another library

A library is any folder in it holding ``.photoapp\\library.db``; its folder name is its name.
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

SETTINGS_KEY = "collection_root"  # only used when running from source (no PhotosLibrary.exe)
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_NOT_LIBRARIES = {"_app"}


@dataclass(frozen=True)
class LibraryInfo:
    path: Path
    items: int | None  # None: its database can't be read
    backup_copy: bool  # a copy on a backup drive: view only

    @property
    def name(self) -> str:
        return self.path.name


def is_library(folder: Path) -> bool:
    return (Path(folder) / APP_DIR / DB_NAME).is_file()


def item_count(folder: Path) -> int | None:
    """Read without opening the library for writing, so it works while another window has it open."""
    db = Path(folder) / APP_DIR / DB_NAME
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=2)) as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM items WHERE deleted_at IS NULL AND id NOT IN "
                "(SELECT paired_raw_id FROM items WHERE paired_raw_id IS NOT NULL)"
            ).fetchone()[0]
    except sqlite3.Error:
        return None


def program_collection() -> Path | None:
    """The built app treats the folder it is in as the collection."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return None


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
                out.append(LibraryInfo(d, item_count(d), is_backup_copy(d)))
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
        Library.open(folder).close()  # Photos\, .photoapp\ and the database; moves nothing
        return folder
