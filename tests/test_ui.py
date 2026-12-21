"""Browse UI: controller, image providers, and the real QML loading cleanly (offscreen)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QMetaObject, QObject, QSize, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

from photolib.core.config import ImportConfig  # noqa: E402
from photolib.core.db import Library  # noqa: E402
from photolib.core.importer import execute_plan, plan_import  # noqa: E402
from photolib.ui.image_provider import FullImageProvider, ThumbProvider  # noqa: E402
from photolib.core import backup as backup_core  # noqa: E402
from photolib.ui.backup_controller import BackupController  # noqa: E402
from photolib.ui.main import create_engine, qml_dir  # noqa: E402
from photolib.ui.models import LibraryController, TimelineModel  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    QQuickStyle.setStyle("FluentWinUI3")
    app = QGuiApplication.instance() or QGuiApplication([])
    yield app


@pytest.fixture
def controller(qapp, sample_dump: Path, library_root: Path, cfg: ImportConfig):
    lib = Library.open(library_root)
    execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    c = LibraryController(lib)
    yield c
    lib.close()


def wait_until(cond, timeout=10.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_timeline_rows_follow_columns(controller: LibraryController) -> None:
    tl: TimelineModel = controller.timeline
    controller.columns = 2
    two = tl.rowCount()
    controller.columns = 10
    ten = tl.rowCount()
    assert two > ten
    first = tl.index(0)
    assert tl.data(first, TimelineModel.RowType) == "header"
    assert tl.data(first, TimelineModel.Title) == "March 2021"
    tiles = tl.data(tl.index(1), TimelineModel.Tiles)
    assert tiles and {"index", "itemId", "video", "selected"} <= set(tiles[0])
    assert controller.years[0] == {"year": 2021, "label": "2021", "row": 0}
    assert controller.rowYear(0) == 2021


def test_filters_reload(controller: LibraryController) -> None:
    assert controller.count == 13
    controller.kind = "video"
    assert controller.count == 3
    controller.kind = "all"
    controller.toggleSource("WhatsApp")
    assert controller.sourceLabel == "Source: all · WhatsApp hidden"
    assert controller.count == 11
    controller.sort = "name"
    assert controller.sortLabel == "File name"
    assert all(controller.timeline.data(controller.timeline.index(r), TimelineModel.RowType) == "tiles"
               for r in range(controller.timeline.rowCount()))
    assert controller.rowYear(0) == -2


def test_selection(controller: LibraryController) -> None:
    changed = []
    controller.timeline.dataChanged.connect(lambda a, b, roles: changed.append(a.row()))
    controller.toggleSelected(0)
    controller.toggleSelected(1)
    assert controller.selectedCount == 2
    row = controller.rowForItem(0)
    assert row in changed
    tiles = controller.timeline.data(controller.timeline.index(row), TimelineModel.Tiles)
    assert tiles[0]["selected"] is True
    controller.toggleSelected(1)
    assert controller.selectedCount == 1
    controller.clearSelection()
    assert controller.selectedCount == 0


def test_details_and_add_tag(controller: LibraryController) -> None:
    index = next(i for i in range(controller.count) if controller.details(i)["filename"] == "20191027_183205.jpg")
    d = controller.details(index)
    assert "Pune" in d["tags"] and d["storedOn"][0]["name"] == "This laptop"
    assert controller.addTag(index, "  Shreyas  ")
    assert "Shreyas" in controller.details(index)["tags"]
    assert not controller.addTag(index, "   ")


def test_search_and_smart_albums(controller: LibraryController) -> None:
    controller.addSearchTag("diwali")
    controller.addSearchTag("Diwali")  # no case-only repeats
    assert controller.searchTags == ["diwali"] and controller.count == 2
    assert controller.statusText == "2 matches for diwali"
    assert controller.saveSearch("All Diwali")
    assert [s["name"] for s in controller.savedSearches] == ["All Diwali"]
    sid = controller.savedSearches[0]["id"]
    assert controller.activeSavedSearch == sid
    controller.clearSearch()
    assert controller.count == 13 and not controller.isSearch and controller.activeSavedSearch == -1
    controller.openSavedSearch(sid)
    assert controller.count == 2 and controller.activeSavedSearch == sid
    controller.clearSearch()
    controller.setSearchText("old stuff")
    assert controller.count == 2
    assert not controller.setDateRange("2020-02-30", "")  # not a real date: ignored
    assert controller.setDateRange("2015-01-01", "2015-12-31") and controller.count == 1
    controller.clearSearch()
    controller.filterYear = 2021
    controller.untaggedOnly = True
    assert controller.extraFilterCount == 2 and controller.count == 2
    controller.clearSearch()
    controller.deleteSavedSearch(sid)
    assert controller.savedSearches == []


def test_bulk_tagging_and_albums(controller: LibraryController) -> None:
    controller.addSearchTag("Goa")
    controller.selectAll()
    assert controller.selectedCount == 2
    assert controller.tagSelection(["Shreyas", "Beach"], "people") == ["Shreyas", "Beach"]
    controller.clearSearch()
    controller.openTag("Shreyas")
    assert controller.count == 2
    assert "Shreyas" in controller.suggestTags("shr", [])
    controller.albumKind = "people"
    albums = controller.albums
    names = [albums.data(albums.index(r), Qt.UserRole + 2) for r in range(albums.rowCount())]
    assert names == ["Beach", "Shreyas"]
    assert controller.albumCounts["people"] == 2
    controller.albumKind = "all"
    controller.albumQuery = "diw"
    assert albums.rowCount() == 2
    # merge from the Manage tags screen; a search naming the old tag follows the merge
    controller.clearSearch()
    controller.addSearchTag("Diwali pics")
    controller.mergeTagNames(["Diwali", "Diwali pics"], "Diwali")
    assert controller.searchTags == ["Diwali"] and controller.count == 2
    assert ["Diwali", "Diwali pics"] not in controller.mergeSuggestions
    tag_list = controller.tagList
    rows = {tag_list.data(tag_list.index(r), Qt.UserRole + 2): r for r in range(tag_list.rowCount())}
    beach_id = tag_list.data(tag_list.index(rows["Beach"]), Qt.UserRole + 1)
    assert controller.renameTag(beach_id, "Beach day")
    controller.removeTagFromItem(0, "Beach day")
    controller.deleteTag(beach_id)
    assert "Beach day" not in controller.tagNames


def test_image_providers(controller: LibraryController) -> None:
    lookup = controller.media_index.get
    jpg_index = next(i for i in range(controller.count) if controller.details(i)["kind"] == "photo")
    item_id = controller.itemIdAt(jpg_index)
    thumbs = ThumbProvider(lookup, controller.library.root, None)
    img = thumbs.render(lookup(item_id), QSize(320, 320))
    assert not img.isNull()
    assert list((controller.library.root / ".photoapp/thumbs").rglob("*.jpg"))
    full = FullImageProvider(lookup, controller.library.root, None)
    assert not full.render(lookup(item_id), QSize(-1, -1)).isNull()


def _load(controller: LibraryController, roots: list[Path] | None = None):
    backup_c = BackupController(controller, roots=lambda: list(roots or []), poll_ms=0)
    engine = create_engine(controller, backup_c)
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
    engine.load(str(qml_dir() / "Main.qml"))
    assert engine.rootObjects(), warnings
    return engine, engine.rootObjects()[0], warnings


def test_qml_timeline_loads_without_warnings(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    for _ in range(20):
        QCoreApplication.processEvents()
    assert controller.columns >= 1
    for section in ("videos", "albums", "people", "places", "tags", "backup", "timeline"):
        win.setProperty("section", section)
        for _ in range(10):
            QCoreApplication.processEvents()
    # a search, a smart album and a selection bring up the chips, sidebar entry and floating bar
    controller.addSearchTag("Diwali")
    controller.saveSearch("Diwali")
    controller.toggleSelected(0)
    for name in ("bulkTag", "albumPicker"):
        popup = win.findChild(QObject, name)
        assert popup is not None, name
        QMetaObject.invokeMethod(popup, "open")
        wait_until(lambda: False, timeout=0.2)
        QMetaObject.invokeMethod(popup, "close")
    controller.clearSearch()
    wait_until(lambda: False, timeout=0.2)
    assert warnings == []
    engine.deleteLater()


def test_qml_viewer_opens_photo_and_offloaded_video(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    photo = next(i for i in range(controller.count) if controller.details(i)["kind"] == "photo")
    win.setProperty("viewerIndex", photo)
    assert wait_until(lambda: False, timeout=0.5) is False  # let it render
    # an offloaded video shows the "on your backup drive" card, never a player
    video = next(i for i in range(controller.count) if controller.details(i)["kind"] == "video")
    controller.library.conn.execute("UPDATE items SET on_laptop = 0 WHERE id = ?", (controller.itemIdAt(video),))
    controller.library.conn.commit()
    win.setProperty("viewerIndex", video)
    wait_until(lambda: False, timeout=0.3)
    win.setProperty("viewerIndex", -1)
    wait_until(lambda: False, timeout=0.2)
    assert warnings == []
    engine.deleteLater()


def _drive(tmp_path: Path, name: str) -> Path:
    d = tmp_path / name
    d.mkdir()
    return d


def test_backup_controller_sync_offload_and_play_from_drive(controller: LibraryController, tmp_path: Path) -> None:
    a, b = _drive(tmp_path, "usbA"), _drive(tmp_path, "usbB")
    roots: list[Path] = []
    bc = BackupController(controller, roots=lambda: list(roots), poll_ms=0)
    plugged: list[tuple[int, str, str]] = []
    bc.drivePlugged.connect(lambda i, label, last: plugged.append((i, label, last)))
    assert bc.drives == [] and bc.canAdd
    roots[:] = [a, b]  # plugged in while being added
    assert bc.addDrive(str(a), "") == ""
    assert bc.addDrive(QUrl.fromLocalFile(str(b)).toString(), "") == ""
    assert not bc.canAdd and [d["label"] for d in bc.drives] == ["Drive A", "Drive B"]
    assert bc.addDrive(str(controller.library.root), "") != ""  # error text, nothing added
    # adding a drive by hand does not prompt; plugging a known one in later does
    assert plugged == [] and all(d["connected"] for d in bc.drives)
    roots[:] = []
    bc.probe_now()
    assert not any(d["connected"] for d in bc.drives)
    roots[:] = [a]
    bc.refresh()  # the real poller runs on a thread
    assert wait_until(lambda: plugged)
    assert plugged[0][1:] == ("Drive A", "Never synced")
    roots[:] = [a, b]
    bc.probe_now()
    bc.syncNow(-1)
    assert bc.busy
    assert wait_until(lambda: not bc.busy, timeout=30)
    assert "Drive A: copied 14 files" in bc.message and "Drive B: copied 14 files" in bc.message
    assert "3 videos moved off the laptop" in bc.message
    assert bc.offloadedCount == 3
    assert all(d["copies"] == d["total"] == 14 and d["lastSync"] == "Today" for d in bc.drives)
    # the offloaded video plays from whichever drive is plugged in
    controller.kind = "video"
    url = controller.videoUrl(0)
    assert url.toLocalFile().startswith(str(a).replace("\\", "/"))
    roots[:] = [b]
    bc.probe_now()
    assert controller.videoUrl(0).toLocalFile().startswith(str(b).replace("\\", "/"))
    assert controller.details(0)["onDrive"] is True
    roots[:] = []
    bc.probe_now()
    assert controller.videoUrl(0).isEmpty() and controller.details(0)["onDrive"] is False
    # verify in the background
    roots[:] = [a]
    bc.probe_now()
    bc.verify(-1)
    assert wait_until(lambda: not bc.busy, timeout=30)
    assert "Drive A: 14 files verified" in bc.message


def test_backup_controller_reports_full_drive(controller: LibraryController, tmp_path: Path, monkeypatch) -> None:
    a = _drive(tmp_path, "usbA")
    bc = BackupController(controller, roots=lambda: [a], poll_ms=0)
    bc.addDrive(str(a), "Small one")
    monkeypatch.setattr(backup_core, "free_space", lambda _p: 1)
    bc.syncNow(-1)
    assert wait_until(lambda: not bc.busy, timeout=30)
    assert bc.message.startswith("Small one: Not enough free space")


def test_ignore_list_editing(controller: LibraryController) -> None:
    assert "DCIM" in controller.tagIgnore
    controller.addIgnore("  Old Phone  ")
    assert "Old Phone" in controller.tagIgnore
    controller.removeIgnore("Old Phone")
    assert "Old Phone" not in controller.tagIgnore


def test_qml_backup_page_and_plug_in_prompt(controller: LibraryController, tmp_path: Path) -> None:
    a = _drive(tmp_path, "usbA")
    roots: list[Path] = []
    engine, win, warnings = _load(controller, roots)
    bc = engine._backup
    win.setProperty("section", "backup")
    wait_until(lambda: False, timeout=0.2)
    roots.append(a)
    bc.addDrive(str(a), "")  # added by hand: no prompt
    assert not win.findChild(QObject, "syncPrompt").property("opened")
    roots.clear()
    bc.probe_now()
    roots.append(a)
    bc.probe_now()
    prompt = win.findChild(QObject, "syncPrompt")
    assert wait_until(lambda: prompt.property("opened"), timeout=2)
    QMetaObject.invokeMethod(prompt, "accept")
    assert wait_until(lambda: not bc.busy and bc.message, timeout=30)
    assert win.property("section") == "backup"
    wait_until(lambda: False, timeout=0.2)
    assert warnings == []
    engine.deleteLater()
