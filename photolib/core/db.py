"""SQLite library database (CLAUDE.md §9), WAL mode."""

from __future__ import annotations

import sqlite3
import time
from datetime import datetime
from pathlib import Path

from photolib.core.config import (
    APP_DIR,
    BACKUP_MARK,
    DB_NAME,
    DEFAULT_TAG_IGNORE,
    DUMP_DIR,
    LIBRARY_DIR,
    OLD_LIBRARY_DIR,
)


class ReadOnlyLibrary(Exception):
    """A change was asked of a library's copy on a backup drive."""


class OldLayout(Exception):
    """A library made by a test version, with Library\\ and _Dump\\ instead of Photos\\ and Inbox\\."""

SCHEMA_VERSION = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id               INTEGER PRIMARY KEY,
    rel_path         TEXT NOT NULL UNIQUE COLLATE NOCASE,  -- relative to the library root, '/'-separated
    filename         TEXT NOT NULL,
    original_name    TEXT NOT NULL,
    original_relpath TEXT NOT NULL,                        -- relative to the dump folder
    kind             TEXT NOT NULL CHECK (kind IN ('photo', 'raw', 'video')),
    taken_at         TEXT,                                 -- ISO local time; NULL = undated
    date_source      TEXT,
    date_confidence  TEXT,
    size             INTEGER NOT NULL,
    sha1             TEXT NOT NULL,
    width            INTEGER,
    height           INTEGER,
    duration         REAL,
    camera           TEXT,
    source           TEXT,
    paired_raw_id    INTEGER REFERENCES items(id) ON DELETE SET NULL,
    on_laptop        INTEGER NOT NULL DEFAULT 1,
    added_at         TEXT NOT NULL,
    deleted_at       TEXT,
    import_id        INTEGER REFERENCES imports(id)
);
CREATE INDEX IF NOT EXISTS items_taken_at ON items(taken_at);
CREATE INDEX IF NOT EXISTS items_sha1 ON items(sha1);
CREATE INDEX IF NOT EXISTS items_size ON items(size);
CREATE INDEX IF NOT EXISTS items_paired_raw ON items(paired_raw_id);  -- schema 4: hides paired RAWs fast

CREATE TABLE IF NOT EXISTS tags (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    kind TEXT NOT NULL DEFAULT 'other'
);

CREATE TABLE IF NOT EXISTS item_tags (
    item_id   INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    tag_id    INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    source    TEXT NOT NULL CHECK (source IN ('folder', 'manual', 'ai', 'auto')),
    import_id INTEGER REFERENCES imports(id),  -- which import added it, so undo can remove it
    PRIMARY KEY (item_id, tag_id)
);
CREATE INDEX IF NOT EXISTS item_tags_tag ON item_tags(tag_id);

CREATE TABLE IF NOT EXISTS saved_searches (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    query_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS imports (
    id          INTEGER PRIMARY KEY,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    dump_path   TEXT NOT NULL,
    file_count  INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL  -- running | interrupted | done | undone
);

CREATE TABLE IF NOT EXISTS moves (
    id        INTEGER PRIMARY KEY,
    import_id INTEGER NOT NULL REFERENCES imports(id),
    from_path TEXT NOT NULL,
    to_path   TEXT NOT NULL,
    sha1      TEXT NOT NULL,
    moved_at  TEXT,   -- NULL while the move is in flight
    undone_at TEXT
);
CREATE INDEX IF NOT EXISTS moves_import ON moves(import_id);

CREATE TABLE IF NOT EXISTS backup_targets (
    id           INTEGER PRIMARY KEY,
    drive_uuid   TEXT NOT NULL UNIQUE,
    label        TEXT NOT NULL,
    last_sync_at TEXT
);

CREATE TABLE IF NOT EXISTS backup_files (
    target_id   INTEGER NOT NULL REFERENCES backup_targets(id),
    item_id     INTEGER NOT NULL REFERENCES items(id),
    sha1        TEXT NOT NULL,
    copied_at   TEXT,
    verified_at TEXT,
    PRIMARY KEY (target_id, item_id)
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS tag_ignore (
    name TEXT PRIMARY KEY COLLATE NOCASE
);
""" + """
-- added in schema version 2 (milestone 6, print queue)
CREATE TABLE IF NOT EXISTS print_items (
    id          INTEGER PRIMARY KEY,
    item_id     INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    status      TEXT NOT NULL CHECK (status IN ('queued', 'exported', 'printed')),
    added_at    TEXT NOT NULL,
    exported_at TEXT,
    printed_at  TEXT,
    export_path TEXT,  -- file name in the Prints folder (only these copies are ever removed)
    export_sha1 TEXT   -- (schema 3) its content when written: an edited or replaced file is never removed
);
CREATE INDEX IF NOT EXISTS print_items_item ON print_items(item_id);
CREATE INDEX IF NOT EXISTS print_items_status ON print_items(status);

-- added in schema version 5: folder-name rules ("Diwali pics" always becomes "Diwali")
CREATE TABLE IF NOT EXISTS tag_rules (
    name TEXT PRIMARY KEY COLLATE NOCASE,  -- a tag name made from a folder name
    tag  TEXT NOT NULL                     -- the tag it becomes
);
"""


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _connect(db: Path, wait_s: float = 15.0, *, wal: bool = True) -> sqlite3.Connection:
    """Open the database in WAL mode. Right after a process using it died, Windows (or a virus
    scanner) can still hold its -wal/-shm files for a moment, which SQLite reports as "disk I/O
    error" or "database is locked": wait and try again rather than fail. Nothing is changed on
    disk between tries."""
    end = time.monotonic() + wait_s
    delay = 0.1
    while True:
        conn = sqlite3.connect(db, timeout=5)
        if not wal:
            return conn
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            return conn
        except sqlite3.OperationalError as exc:
            conn.close()
            transient = "disk i/o error" in str(exc).lower() or "locked" in str(exc).lower()
            if not transient or time.monotonic() >= end:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 1.0)


def is_backup_copy(root: Path) -> bool:
    return (Path(root) / BACKUP_MARK).is_dir()


class Library:
    """A library folder: ``Photos\\`` tree plus ``.photoapp\\library.db``."""

    def __init__(self, root: Path, conn: sqlite3.Connection) -> None:
        self.root = root
        self.conn = conn

    @property
    def library_dir(self) -> Path:
        return self.root / LIBRARY_DIR

    @classmethod
    def open(cls, root: Path | str) -> Library:
        root = Path(root).resolve()
        if (root / OLD_LIBRARY_DIR).is_dir() and not (root / LIBRARY_DIR).is_dir() \
                and (root / APP_DIR / DB_NAME).is_file():
            raise OldLayout(f"{root} was made by a test version of the app (it has {OLD_LIBRARY_DIR}\\, "
                            f"not {LIBRARY_DIR}\\). Start a new library and import again.")
        (root / APP_DIR).mkdir(parents=True, exist_ok=True)
        (root / LIBRARY_DIR).mkdir(exist_ok=True)
        backup_copy = is_backup_copy(root)
        # A drive's copy stays one self-contained file (no -wal beside it) and is read only.
        conn = _connect(root / APP_DIR / DB_NAME, wal=not backup_copy)
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=FULL")  # an undo log must survive a power cut
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            conn.executescript(SCHEMA)
            conn.executemany(
                "INSERT OR IGNORE INTO tag_ignore(name) VALUES (?)",
                [(n,) for n in DEFAULT_TAG_IGNORE],
            )
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            conn.commit()
        elif version < SCHEMA_VERSION:
            conn.executescript(SCHEMA)  # every statement is CREATE ... IF NOT EXISTS: adds what is new
            cols = {r[1] for r in conn.execute("PRAGMA table_info(print_items)")}
            if "export_sha1" not in cols:  # schema 2 -> 3
                conn.execute("ALTER TABLE print_items ADD COLUMN export_sha1 TEXT")
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            conn.commit()
        if backup_copy:
            conn.execute("PRAGMA query_only=ON")  # every write through this connection fails
        else:
            lib = cls(root, conn)
            if lib.dump_dir == root / DUMP_DIR:  # the default Inbox (a folder chosen in Settings is left alone)
                (root / DUMP_DIR).mkdir(exist_ok=True)
            return lib
        return cls(root, conn)

    def setting(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row and row[0] is not None else default

    def set_setting(self, key: str, value: str | None) -> None:
        self.conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (key, value))
        self.conn.commit()

    @property
    def dump_dir(self) -> Path:
        """Where the user drops folders to import (Settings); ``<library>\\Inbox`` by default."""
        return Path(self.setting("dump_path") or self.root / DUMP_DIR)

    def require_writable(self, what: str) -> None:
        if self.is_backup_copy:
            raise ReadOnlyLibrary(f"{self.root} is a copy on a backup drive: it is view only ({what} is "
                                  "done on the laptop).")

    @property
    def is_backup_copy(self) -> bool:
        """This is a library's copy on a backup drive: view only (the next sync replaces it)."""
        return is_backup_copy(self.root)

    def tag_rules(self) -> dict[str, str]:
        """Folder-name rules: casefolded folder tag -> the tag it becomes."""
        return {name.casefold(): tag for name, tag in self.conn.execute("SELECT name, tag FROM tag_rules")}

    def tag_ignore(self) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT name FROM tag_ignore ORDER BY name")]

    def close(self) -> None:
        self.conn.close()
