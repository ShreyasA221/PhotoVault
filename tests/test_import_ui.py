"""Milestone 5: the Import screen's controller and QML (Scan -> Review -> Move, undo)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QSettings, Qt  # noqa: E402

from photolib.core.config import ImportConfig  # noqa: E402
from photolib.core.db import Library  # noqa: E402
from photolib.ui.app_settings import AppSettings  # noqa: E402
from photolib.ui.backup_controller import BackupController  # noqa: E402
from photolib.ui.import_controller import ImportController  # noqa: E402
from photolib.ui.main import create_engine, qml_dir  # noqa: E402
from photolib.ui.models import LibraryController  # noqa: E402
from tests.test_review import _goa_dump  # noqa: E402
from tests.test_ui import qapp, wait_until  # noqa: E402,F401


@pytest.fixture
def empty(qapp, sample_dump: Path, library_root: Path):  # noqa: F811
    lib = Library.open(library_root)
    c = LibraryController(lib)
    yield c
    lib.close()


def _rows(model) -> dict[str, dict]:
    keys = ["name", "count", "kind", "kindLabel", "on", "existing", "folders"]
    out = {}
    for r in range(model.rowCount()):
        row = {k: model.data(model.index(r), Qt.UserRole + 1 + n) for n, k in enumerate(keys)}
        out[row["name"]] = row
    return out


def _scan(ic: ImportController) -> None:
    ic.scan()
    assert wait_until(lambda: ic.step != "scanning", timeout=60), ic.stage
    assert ic.step == "review", ic.message


def test_scan_review_pause_resume_and_undo(empty: LibraryController, cfg: ImportConfig) -> None:
    ic = ImportController(empty, cfg)
    assert ic.step == "start" and ic.dumpEntries > 0
    assert Path(ic.dumpPath) == empty.library.root / "Inbox"
    _scan(ic)
    s = ic.summary
    assert (s["toMove"], s["duplicates"], s["undated"], s["months"]) == (14, 1, 1, 6)
    rows = _rows(ic.tags)
    assert rows["Pune"]["count"] == 3 and rows["Pune"]["on"]
    # review choices
    ic.setTagOn("Family", False)
    ic.renameTag("Goa", "Goa trip")
    ic.setTagKind("Pune", "place")
    assert ["Diwali", "Diwali pics"] in ic.mergeSuggestions
    ic.mergeTags(["Diwali", "Diwali pics"], "Diwali")
    rows = _rows(ic.tags)
    assert not rows["Family"]["on"] and "Goa trip" in rows and "Diwali pics" not in rows
    assert rows["Pune"]["kind"] == "place"
    assert ic.mergeSuggestions == []
    # pause straight away: nothing (or little) moves, and the import is resumable
    ic.move()
    ic.stop()
    assert wait_until(lambda: ic.step != "moving", timeout=60)
    if ic.step == "start":
        assert "Paused" in ic.message
        _scan(ic)  # the choices survive the rescan of the same dump
        assert not _rows(ic.tags)["Family"]["on"]
        ic.move()
        assert wait_until(lambda: ic.step != "moving", timeout=60)
    assert ic.step == "done", ic.message
    assert len(ic.imports) == 1 and ic.imports[0]["canUndo"]
    assert empty.count == 13  # RAW shown with its JPG
    kinds = dict(empty.library.conn.execute("SELECT name, kind FROM tags"))
    assert kinds["Pune"] == "place" and "Goa trip" in kinds and "Family" not in kinds and "Diwali pics" not in kinds
    # thumbnails are made in the background after the move
    thumbs_dir = empty.library.root / ".photoapp/thumbs"
    assert wait_until(lambda: len(list(thumbs_dir.rglob("*.jpg"))) >= 10, timeout=30)
    # undo the whole import from the screen
    ic.startOver()
    ic.undoImport(ic.imports[0]["id"])
    assert wait_until(lambda: ic.step != "moving", timeout=60)
    assert "moved 16 files back" in ic.message  # 14 items, the clip's XML, the duplicate
    assert empty.count == 0 and ic.imports[0]["status"] == "undone"


def test_clock_suggestion_from_the_screen(empty: LibraryController, cfg: ImportConfig) -> None:
    _goa_dump(empty.library.dump_dir)
    ic = ImportController(empty, cfg)
    _scan(ic)
    (sug,) = ic.clockSuggestions
    assert sug["folder"] == "2018 Goa" and sug["label"] == "+1 year" and not sug["applied"]
    ic.applyShift("2018 Goa")
    (applied,) = ic.clockSuggestions
    assert applied["applied"] and "shifted by +1 year" in applied["text"]
    ic.clearShift("2018 Goa")
    assert not ic.clockSuggestions[0]["applied"]


def test_dump_path_setting(empty: LibraryController, cfg: ImportConfig, tmp_path: Path) -> None:
    ic = ImportController(empty, cfg)
    other = tmp_path / "elsewhere"
    other.mkdir()
    assert ic.setDumpPath(str(other)) == ""
    assert Path(ic.dumpPath) == other and ic.dumpEntries == 0
    assert ic.setDumpPath(str(empty.library.library_dir / "2019")) != ""
    ic.scan()
    assert wait_until(lambda: ic.step == "start", timeout=30)  # empty folder: back to the start
    assert "Nothing to import" in ic.message


def test_inbox_cannot_change_while_an_import_is_open(empty: LibraryController, cfg: ImportConfig, tmp_path: Path) -> None:
    ic = ImportController(empty, cfg)
    before = ic.dumpPath
    _scan(ic)  # the review on screen was planned from this Inbox
    other = tmp_path / "elsewhere"
    other.mkdir()
    assert "Finish or cancel" in ic.setDumpPath(str(other))
    assert ic.dumpPath == before


def test_switch_library_starts_the_picker(qapp, tmp_path: Path) -> None:  # noqa: F811
    a = AppSettings(tmp_path, QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    assert not a.switch_requested
    a.switchLibrary()  # ends this library's window; main() then shows the picker again
    assert a.switch_requested


def test_qml_import_screen(empty: LibraryController, cfg: ImportConfig, tmp_path: Path) -> None:
    _goa_dump(empty.library.dump_dir)
    ic = ImportController(empty, cfg)
    store = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
    engine = create_engine(empty, BackupController(empty, roots=lambda: [], poll_ms=0), ic,
                           AppSettings(empty.library.root, store))
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
    engine.load(str(qml_dir() / "Main.qml"))
    win = engine.rootObjects()[0]
    win.setProperty("section", "import")
    wait_until(lambda: False, timeout=0.3)
    _scan(ic)
    wait_until(lambda: False, timeout=0.3)
    ic.applyShift("2018 Goa")
    ic.setTagOn("Goa", False)
    wait_until(lambda: False, timeout=0.3)
    ic.move()
    assert wait_until(lambda: ic.step == "done", timeout=60)
    wait_until(lambda: False, timeout=0.3)
    assert win.findChild(QObject, "undoConfirm") is not None
    win.setProperty("section", "backup")
    wait_until(lambda: False, timeout=0.3)
    assert warnings == []
    ic.shutdown()
    engine.deleteLater()


def test_dump_count_follows_the_move(empty: LibraryController, cfg: ImportConfig) -> None:
    ic = ImportController(empty, cfg)
    before = ic.dumpEntries
    assert before == 16  # 15 photos/videos + the a6100 thumbnail JPG the scan skips as junk
    _scan(ic)
    ic.move()
    assert wait_until(lambda: ic.step == "done", timeout=60)
    assert ic.dumpEntries == 1  # only the a6100 thumbnail is left (the duplicate is in Duplicates)


def test_status_bar_and_result_dialog(empty: LibraryController, cfg: ImportConfig, tmp_path: Path) -> None:
    """Each import shows its phase and counts while it runs, and a result dialog at the end."""
    ic = ImportController(empty, cfg)
    store = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
    engine = create_engine(empty, BackupController(empty, roots=lambda: [], poll_ms=0), ic,
                           AppSettings(empty.library.root, store))
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
    engine.load(str(qml_dir() / "Main.qml"))
    win = engine.rootObjects()[0]
    win.setProperty("section", "import")
    bar = win.findChild(QObject, "importStatusBar")
    phases_seen: set[int] = set()
    ic.progressChanged.connect(lambda: phases_seen.add(ic.phase))
    ic.scan()
    assert wait_until(lambda: bar.property("visible"), timeout=10)
    assert wait_until(lambda: ic.step == "review", timeout=60)
    assert {0, 1, 2, 3} <= phases_seen and not bar.property("visible")
    assert ic.counts["found"] == 15
    finished = []
    ic.finished.connect(lambda: finished.append(dict(ic.result)))
    ic.move()
    assert wait_until(lambda: finished, timeout=60)
    assert 4 in phases_seen
    r = finished[0]
    assert (r["found"], r["imported"], r["duplicates"], r["left"]) == (15, 14, 1, 0)
    assert r["videos"] == 3 and r["photos"] == 11 and r["skipped"] == 5 and r["undated"] == 1
    assert r["checkOk"] and r["checkText"].startswith("Count check passed: all 15 files")
    assert ic.counts["imported"] == 14 and ic.counts["duplicates"] == 1
    dialog = win.findChild(QObject, "importResult")
    assert wait_until(lambda: dialog.property("opened"), timeout=3)
    assert win.findChild(QObject, "checkText").property("text") == r["checkText"]
    wait_until(lambda: False, timeout=0.3)
    assert warnings == []
    ic.shutdown()
    engine.deleteLater()
