"""Audit fixes: one program per library, checked database copies on the drives, _Removed log,
read-only files, isolated settings."""

from __future__ import annotations

import os
import sqlite3
import stat
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from photolib.core import backup
from photolib.core.backup import ARCHIVE_DIR, DB_HISTORY_DIR, DB_HISTORY_KEEP, REMOVED_DIR, REMOVED_LOG
from photolib.core.config import ImportConfig
from photolib.core.db import Library
from photolib.core.importer import execute_plan, plan_import
from photolib.core.lock import LibraryBusy, LibraryLock

REPO = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ lock


def test_second_lock_on_the_same_library_is_refused(library_root: Path) -> None:
    with LibraryLock(library_root):
        with pytest.raises(LibraryBusy):
            LibraryLock(library_root).acquire()
    with LibraryLock(library_root) as again:  # free again once released
        assert again.held


def test_cli_refuses_a_library_that_is_in_use(library_root: Path) -> None:
    def imports() -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-m", "photolib.cli", "imports", "--library", str(library_root)],
                              cwd=REPO, capture_output=True, text=True, timeout=60)

    with LibraryLock(library_root):  # e.g. the app is open on it
        busy = imports()
    assert busy.returncode == 3 and "already open" in busy.stderr
    assert imports().returncode == 0


def test_lock_of_a_killed_process_does_not_linger(library_root: Path) -> None:
    code = ("import os, sys; from photolib.core.lock import LibraryLock; "
            "LibraryLock(sys.argv[1]).acquire(); os._exit(9)")
    proc = subprocess.run([sys.executable, "-c", code, str(library_root)], cwd=REPO, timeout=60)
    assert proc.returncode == 9
    with LibraryLock(library_root) as lock:
        assert lock.held


# ------------------------------------------------------------------ library.db on the drives


@pytest.fixture
def drive(imported: Library, tmp_path: Path) -> backup.ConnectedDrive:
    d = tmp_path / "usbA"
    d.mkdir()
    backup.add_target(imported, d)
    (found,) = backup.find_connected(imported, [d])
    return found


def test_previous_database_copies_are_kept(imported: Library, drive: backup.ConnectedDrive, monkeypatch) -> None:
    stamps = iter(f"2026010{n}" for n in range(1, 10))

    class FakeNow:
        @staticmethod
        def now():
            from datetime import datetime
            return datetime.strptime(next(stamps), "%Y%m%d")

    monkeypatch.setattr(backup, "datetime", FakeNow)
    monkeypatch.setattr(backup, "DB_HISTORY_KEEP", 3)
    for _ in range(5):
        backup.copy_database(imported, drive.archive)
    history = sorted(p.name for p in (drive.archive / DB_HISTORY_DIR).iterdir())
    assert history == ["library-20260102-000000.db", "library-20260103-000000.db", "library-20260104-000000.db"]
    with closing(sqlite3.connect(drive.archive / "library.db")) as c:
        assert c.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 14
    assert DB_HISTORY_KEEP == 10  # the real setting


def test_damaged_database_never_replaces_the_drive_copy(
        imported: Library, drive: backup.ConnectedDrive, monkeypatch) -> None:
    backup.sync(imported, drive)
    good = (drive.archive / "library.db").read_bytes()
    monkeypatch.setattr(backup, "_integrity_problems", lambda db: ["row 7 missing from index items_rel"])
    imported.conn.execute("UPDATE items SET camera = 'changed'")
    imported.conn.commit()
    before = imported.conn.execute("SELECT last_sync_at FROM backup_targets").fetchone()[0]
    res = backup.sync(imported, drive)
    assert any("integrity check" in f for f in res.failed)
    assert (drive.archive / "library.db").read_bytes() == good
    assert not list(drive.archive.glob("*.photoapp-partial"))
    assert imported.conn.execute("SELECT last_sync_at FROM backup_targets").fetchone()[0] == before


def test_moves_into_removed_are_logged(imported: Library, drive: backup.ConnectedDrive) -> None:
    backup.sync(imported, drive)
    rel = imported.conn.execute("SELECT rel_path FROM items WHERE kind = 'photo' LIMIT 1").fetchone()[0]
    imported.conn.execute("UPDATE items SET deleted_at = 'x' WHERE rel_path = ?", (rel,))
    imported.conn.commit()
    (imported.root / rel).unlink()  # generated sample file
    backup.sync(imported, drive)
    log = (drive.archive / REMOVED_DIR / REMOVED_LOG).read_text(encoding="utf-8").splitlines()
    assert len(log) == 1 and f"\t{rel}\t->\t{REMOVED_DIR}/{rel}" in log[0]
    assert (drive.archive / REMOVED_DIR / rel).is_file()


# ------------------------------------------------------------------ read-only files


def test_read_only_files_are_writable_in_the_library(
        sample_dump: Path, library_root: Path, cfg: ImportConfig) -> None:
    src = sample_dump / "Oct 2019 Goa" / "beach.jpg"
    dup = sample_dump / "Backup" / "Diwali pics" / "DSC01234.JPG"
    for p in (src, dup):
        os.chmod(p, stat.S_IREAD)
    with closing(Library.open(library_root)) as lib:
        result = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    assert result.check.ok and not result.errors
    moved = library_root / "Library/2019/2019-10/20191001_000000.jpg"
    assert os.stat(moved).st_mode & stat.S_IWRITE
    set_aside = sample_dump / "_duplicates" / "Backup" / "Diwali pics" / "DSC01234.JPG"
    assert not os.stat(set_aside).st_mode & stat.S_IWRITE  # the user's duplicate keeps its flag
    os.chmod(set_aside, stat.S_IWRITE | stat.S_IREAD)


# ------------------------------------------------------------------ settings


def test_tests_never_use_the_real_settings_store(_isolated_app_settings: Path) -> None:
    from PySide6.QtCore import QSettings

    s = QSettings()  # how the app opens its settings
    assert s.format() == QSettings.IniFormat
    assert Path(s.fileName()).resolve().is_relative_to(_isolated_app_settings.resolve())


def test_open_waits_out_a_transient_disk_io_error(tmp_path: Path, monkeypatch) -> None:
    """Just after a killed process, Windows can briefly hold the WAL files: opening retries."""
    from photolib.core import db as dbmod

    real_connect = sqlite3.connect
    fails = {"left": 2}

    class Flaky:
        def __init__(self, conn):
            self._conn = conn

        def execute(self, sql, *a):
            if sql.startswith("PRAGMA journal_mode") and fails["left"]:
                fails["left"] -= 1
                raise sqlite3.OperationalError("disk I/O error")
            return self._conn.execute(sql, *a)

        def close(self):
            self._conn.close()

    monkeypatch.setattr(dbmod.sqlite3, "connect", lambda *a, **k: Flaky(real_connect(*a, **k)))
    conn = dbmod._connect(tmp_path / "x.db", wait_s=5)
    assert fails["left"] == 0
    conn.close()

    fails["left"] = 99  # a lasting error is still reported
    with pytest.raises(sqlite3.OperationalError):
        dbmod._connect(tmp_path / "x.db", wait_s=0.3)
