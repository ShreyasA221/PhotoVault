"""The collection folder (PhotosLibrary\\ with Home\\, Prajakta Mobile\\ ...), the picker, and
libraries opened from a backup drive (view only)."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QSettings  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

from photolib.core import backup, printing  # noqa: E402
from photolib.core.config import ImportConfig  # noqa: E402
from photolib.core.db import Library, OldLayout, ReadOnlyLibrary  # noqa: E402
from photolib.core.importer import execute_plan, plan_import  # noqa: E402
from photolib.core.lock import LibraryLock  # noqa: E402
from photolib.ui.collection import Collection, check_name  # noqa: E402
from photolib.ui.main import qml_dir  # noqa: E402
from photolib.ui.models import LibraryController  # noqa: E402
from photolib.ui.picker import PickerController  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    QQuickStyle.setStyle("FluentWinUI3")
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def store(tmp_path: Path) -> QSettings:
    return QSettings(str(tmp_path / "app.ini"), QSettings.IniFormat)


def test_new_libraries_are_folders_in_the_collection(qapp, tmp_path: Path, store: QSettings) -> None:
    col = tmp_path / "PhotosLibrary"
    col.mkdir()
    (col / "_app").mkdir()  # the program's own folder is never a library
    (col / "Notes").mkdir()  # nor is any other folder
    picker = PickerController(Collection(col), store)
    assert picker.libraries == []
    assert picker.create("Home") == "" and picker.create("Prajakta Mobile") == ""
    assert [r["name"] for r in picker.libraries] == ["Home", "Prajakta Mobile"]
    for name in ("Home", "Prajakta Mobile"):
        assert (col / name / ".photoapp" / "library.db").is_file() and (col / name / "Photos").is_dir()
        assert (col / name / "Inbox").is_dir()  # ready for the first folders to import
    assert "already" in picker.create("home")  # Windows names ignore case
    assert picker.create("a/b") != "" and picker.create("") != "" and picker.create(".x") != ""
    assert check_name("CON") != "" and check_name("Trip 2024") == ""
    lib = Library.open(col / "Prajakta Mobile")
    assert LibraryController(lib).libraryName == "Prajakta Mobile"
    lib.close()


def test_open_refuses_a_library_open_elsewhere_and_remembers_the_last(qapp, tmp_path: Path, store) -> None:
    col = tmp_path / "PhotosLibrary"
    col.mkdir()
    picker = PickerController(Collection(col), store)
    picker.create("A")
    picker.create("B")
    chosen: list[str] = []
    picker.chosen.connect(chosen.append)
    with LibraryLock(col / "B"):  # B is open in another window
        assert "already open" in picker.open(str(col / "B"))
    assert chosen == [] and picker.choice is None
    assert picker.open(str(col / "A")) == "" and picker.choice == col / "A"
    picker.refresh()
    assert [r["last"] for r in picker.libraries] == [True, False]


def test_a_test_version_library_is_refused_with_a_clear_message(tmp_path: Path) -> None:
    old = tmp_path / "Old"
    (old / "Library").mkdir(parents=True)
    (old / ".photoapp").mkdir()
    sqlite3.connect(old / ".photoapp" / "library.db").close()
    with pytest.raises(OldLayout, match="test version"):
        Library.open(old)


def test_picker_qml_loads_without_warnings(qapp, tmp_path: Path, store: QSettings) -> None:
    col = tmp_path / "PhotosLibrary"
    col.mkdir()
    picker = PickerController(Collection(col), store)
    picker.create("Home")
    engine = QQmlApplicationEngine()
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
    engine.rootContext().setContextProperty("picker", picker)
    engine.load(str(qml_dir() / "LibraryPicker.qml"))
    assert engine.rootObjects(), warnings
    for _ in range(20):
        QCoreApplication.processEvents()
    assert warnings == []
    for root in engine.rootObjects():
        root.close()
        root.deleteLater()
    QCoreApplication.processEvents()
    engine.deleteLater()


# ------------------------------------------------------------------ the drive: same tree, view only


@pytest.fixture
def synced(qapp, sample_dump: Path, library_root: Path, cfg: ImportConfig, tmp_path: Path):
    """The Home library imported and synced to drive E."""
    lib = Library.open(library_root)
    execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    drive_root = tmp_path / "E"
    drive_root.mkdir()
    target = backup.add_target(lib, drive_root)
    drive = backup.ConnectedDrive(target, backup.archive_for(drive_root, lib.root))
    result = backup.sync(lib, drive)
    assert not result.failed, result.failed
    yield lib, drive_root, drive
    lib.close()


def test_drive_holds_the_same_tree(synced) -> None:
    lib, drive_root, drive = synced
    copy = drive_root / "PhotosLibrary" / "Home"
    assert drive.archive == copy
    assert (copy / ".photoapp" / "library.db").is_file()  # browsable on its own
    assert (copy / ".backup" / "drive-id").is_file()
    assert sorted(p.relative_to(copy).as_posix() for p in (copy / "Photos").rglob("*") if p.is_file()) == \
        sorted(p.relative_to(lib.root).as_posix() for p in lib.library_dir.rglob("*") if p.is_file())
    assert not (copy / "Inbox").exists() and not (copy / "Prints").exists()
    # the picker on the drive sees it as a view-only backup copy
    row = PickerController(Collection(drive_root / "PhotosLibrary")).libraries[0]
    assert row["name"] == "Home" and row["backupCopy"] and "view only" in row["detail"]


def test_drive_copy_opens_view_only(synced) -> None:
    lib, _drive_root, drive = synced
    copy = Library.open(drive.archive)
    try:
        assert copy.is_backup_copy
        c = LibraryController(copy)
        assert c.readOnly and c.count == LibraryController(lib).count
        notices: list[tuple[str, bool]] = []
        c.notice.connect(lambda text, ok: notices.append((text, ok)))
        c.selectAll()  # selecting and browsing work
        assert c.tagSelection(["Nope"], "people") == []  # changes are refused, as a warning (no ✓)
        assert notices and notices[-1][1] is False and "view only" in notices[-1][0]
        # settings can't be changed on the drive either
        from photolib.ui.import_controller import ImportController
        from photolib.ui.print_controller import PrintController
        assert "view only" in ImportController(c).setDumpPath(str(_drive_root))
        assert "view only" in PrintController(c).setPrintFolder("")
        assert copy.setting("print_dir") is None
        c.toggleMonth(0)  # folding works, it just isn't saved
        with pytest.raises(sqlite3.OperationalError):
            copy.conn.execute("INSERT INTO tags(name) VALUES ('x')")
        with pytest.raises(ReadOnlyLibrary):
            printing.export(copy)
        with pytest.raises(ReadOnlyLibrary):
            backup.sync(copy, drive)
    finally:
        copy.close()
    # browsing the drive left no SQLite working files beside its database
    assert not list((drive.archive / ".photoapp").glob("library.db-*"))


def test_sync_waits_while_the_drive_copy_is_open(synced) -> None:
    lib, _drive_root, drive = synced
    with LibraryLock(drive.archive):  # the drive copy is open in a window
        with pytest.raises(backup.BackupError, match="open in a window"):
            backup.sync(lib, drive)
    assert not backup.sync(lib, drive).failed


def test_program_is_copied_next_to_the_libraries(tmp_path: Path) -> None:
    app = tmp_path / "laptop" / "PhotosLibrary"
    (app / "_app" / "PySide6").mkdir(parents=True)
    (app / "PhotosLibrary.exe").write_bytes(b"exe")
    (app / "photolib.exe").write_bytes(b"cli")
    (app / "_app" / "PySide6" / "Qt6Core.dll").write_bytes(b"dll")
    (app / "Home").mkdir()  # libraries are not program files
    (app / "Home" / "secret.jpg").write_bytes(b"x")
    drive = tmp_path / "E" / "PhotosLibrary"
    assert backup.copy_program(app, drive) == []
    assert (drive / "PhotosLibrary.exe").read_bytes() == b"exe"
    assert (drive / "_app" / "PySide6" / "Qt6Core.dll").is_file()
    assert not (drive / "Home").exists()
    assert backup.copy_program(app, drive) == []  # nothing changed: nothing copied again


def test_picker_shows_photo_and_video_counts_and_sizes(qapp, tmp_path: Path, store) -> None:
    col = tmp_path / "PhotosLibrary"
    col.mkdir()
    picker = PickerController(Collection(col), store)
    picker.create("Home")
    lib = Library.open(col / "Home")
    rows = [("a.jpg", "photo", 3_000_000, None), ("a.arw", "raw", 20_000_000, None),
            ("b.jpg", "photo", 2_000_000, None), ("c.mp4", "video", 50 * 1024 * 1024, None),
            ("d.jpg", "photo", 9, "2026-01-01")]  # removed: not counted
    for n, (name, kind, size, deleted) in enumerate(rows):
        lib.conn.execute(
            "INSERT INTO items(rel_path, filename, original_name, original_relpath, kind, size, sha1, added_at, deleted_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, '2026-01-01', ?)", (name, name, name, name, kind, size, f"{n:040d}", deleted))
    raw_id = lib.conn.execute("SELECT id FROM items WHERE filename = 'a.arw'").fetchone()[0]
    lib.conn.execute("UPDATE items SET paired_raw_id = ? WHERE filename = 'a.jpg'", (raw_id,))
    lib.conn.commit()
    lib.close()
    picker.refresh()
    (row,) = picker.libraries
    assert (row["photos"], row["videos"]) == ("2", "1")  # the RAW + JPG pair is one photo
    assert row["photoSize"] == "23.8 MB" and row["videoSize"] == "50.0 MB"


def test_app_settings_live_in_the_collection_folder(qapp, tmp_path: Path) -> None:
    """No registry: the last-opened library is in PhotosLibrary.ini beside the libraries, by
    folder name, so the whole folder can be copied or moved to another drive letter."""
    col = tmp_path / "PhotosLibrary"
    col.mkdir()
    picker = PickerController(Collection(col))  # the default store
    picker.create("Home")
    picker.create("Prajakta Mobile")
    assert picker.open(str(col / "Prajakta Mobile")) == ""
    text = (col / "PhotosLibrary.ini").read_text(encoding="utf-8")
    assert "last_library=Prajakta Mobile" in text and str(tmp_path) not in text
    moved = tmp_path / "moved" / "PhotosLibrary"
    moved.parent.mkdir()
    col.rename(moved)
    again = PickerController(Collection(moved))
    assert [r["last"] for r in again.libraries] == [False, True]
