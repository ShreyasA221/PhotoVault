"""Browse UI: controller, image providers, and the real QML loading cleanly (offscreen)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Q_ARG, QCoreApplication, QMetaObject, QObject, QSize, Qt, QUrl  # noqa: E402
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



def test_thumbnails_of_photos_outside_the_current_view(controller: LibraryController) -> None:
    """Album covers and the print queue show photos the timeline isn't showing right now."""
    photo_id = next(controller.itemIdAt(i) for i in range(controller.count) if controller.details(i)["kind"] == "photo")
    controller.kind = "video"  # the timeline now shows videos only
    assert photo_id not in controller.media_index
    media = controller.media(photo_id)
    assert media is not None and media[0].is_file() and media[2] == "photo"
    img = ThumbProvider(controller.media, controller.library.root, None).render(media, QSize(320, 320))
    assert not img.isNull()
    assert controller.media(999_999) is None


def test_missing_thumbnails_are_made_in_the_background(controller: LibraryController) -> None:
    import shutil

    from photolib.ui.image_provider import ThumbMemory, ThumbWarmer

    app_dir = controller.library.root / ".photoapp"
    shutil.rmtree(app_dir / "thumbs", ignore_errors=True)
    everything = controller.all_media()
    assert len(everything) >= controller.count  # not just what the timeline shows
    memory = ThumbMemory()
    warmer = ThumbWarmer(everything, app_dir, memory).start()
    warmer.thread.join(60)
    photos = [m for m in everything if m[2] != "video"]
    assert all((app_dir / "thumbs" / sha1[:2] / f"{sha1}_320.jpg").is_file() for _p, sha1, _k in photos)
    assert len(memory) >= len(photos)
    # a second run finds them all made and makes nothing
    again = ThumbWarmer(everything, app_dir).start()
    again.thread.join(60)
    assert again.made == 0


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


def test_qml_viewer_opens_photo_and_video(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    photo = next(i for i in range(controller.count) if controller.details(i)["kind"] == "photo")
    win.setProperty("viewerIndex", photo)
    assert wait_until(lambda: False, timeout=0.5) is False  # let it render
    # videos always play from the laptop
    video = next(i for i in range(controller.count) if controller.details(i)["kind"] == "video")
    url = controller.videoUrl(video)
    assert Path(url.toLocalFile()) == controller.library.root / controller.details(video)["relPath"]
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


def test_backup_controller_sync_and_verify(controller: LibraryController, tmp_path: Path) -> None:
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
    assert "moved off the laptop" not in bc.message
    assert all(d["copies"] == d["total"] == 14 and d["lastSync"] == "Today" for d in bc.drives)
    assert all((controller.library.root / controller.details(i)["relPath"]).is_file()
               for i in range(controller.count))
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
    assert controller.addIgnore("  Old Phone  ") == ""
    assert "Old Phone" in controller.tagIgnore
    assert "already" in controller.addIgnore("old phone")  # says why nothing changed
    assert controller.addIgnore("   ") == "Type a folder name."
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


# ------------------------------------------------------------------ collapsing, select month, album sections


def _headers(c: LibraryController) -> list[int]:
    return [n for n, r in enumerate(c.timeline.rows()) if r.kind == "header"]


def test_collapse_month_keeps_other_rows_and_is_remembered(controller: LibraryController) -> None:
    tl = controller.timeline
    controller.columns = 1  # one tile per row: every month has visible tile rows
    before = list(tl.rows())
    first = _headers(controller)[0]
    removed: list[tuple[int, int]] = []
    resets: list[int] = []
    tl.rowsRemoved.connect(lambda _p, a, b: removed.append((a, b)))
    tl.modelReset.connect(lambda: resets.append(1))
    controller.toggleMonth(first)
    month = before[first]
    assert tl.data(tl.index(first), TimelineModel.Collapsed) is True
    assert resets == [] and removed == [(first + 1, first + month.count)]  # only its tiles went
    assert tl.rowCount() == len(before) - month.count
    assert not controller.allCollapsed
    # an item of a folded month reveals its heading
    assert controller.rowForItem(month.start) == first
    # remembered for this library
    again = LibraryController(controller.library)
    assert [r.collapsed for r in again.timeline.rows() if r.kind == "header"][0] is True
    controller.setAllCollapsed(True)
    assert controller.allCollapsed and all(r.kind == "header" for r in tl.rows())
    controller.setAllCollapsed(False)
    assert tl.rows() == [r for r in before]  # back to the original layout


def test_select_month_then_tag_it(controller: LibraryController) -> None:
    first = _headers(controller)[0]
    month = controller.timeline.rows()[first]
    controller.selectMonth(first)
    assert controller.selectedCount == month.count and controller.monthSelected(first)
    assert controller.tagSelection(["Whole month"], "event") == ["Whole month"]
    controller.clearSelection()
    controller.openTag("Whole month")
    assert controller.count == month.count
    controller.clearSearch()
    controller.selectMonth(first)
    controller.selectMonth(first)  # second click unselects the month
    assert controller.selectedCount == 0


def test_tagging_does_not_rebuild_tile_rows(controller: LibraryController) -> None:
    """After a tag edit only month headings change: tiles (and their thumbnails) stay."""
    tl = controller.timeline
    controller.toggleSelected(0)
    changed: list[int] = []
    resets: list[int] = []
    tl.dataChanged.connect(lambda a, b, roles=None: changed.extend(range(a.row(), b.row() + 1)))
    tl.modelReset.connect(lambda: resets.append(1))
    controller.tagSelection(["Fresh"], "other")
    assert resets == []
    assert changed and all(tl.rows()[n].kind == "header" for n in changed)


def test_album_sections_fold_under_all(controller: LibraryController) -> None:
    controller.albumKind = "all"
    sections = controller.albumSections
    kinds = [s["kind"] for s in sections]
    assert kinds and kinds == sorted(kinds, key=["event", "people", "place", "other", "source"].index)
    assert sum(s["count"] for s in sections) == controller.albums.rowCount()
    kind = kinds[0]
    controller.toggleAlbumSection(kind)
    assert next(s for s in controller.albumSections if s["kind"] == kind)["collapsed"] is True
    controller.albumKind = kind  # a single-kind tab never hides its albums
    assert controller.albumSections[0]["collapsed"] is False
    controller.albumKind = "all"
    controller.toggleAlbumSection(kind)
    assert not any(s["collapsed"] for s in controller.albumSections)


def test_qml_scrollbar_select_all_and_folding(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    wait_until(lambda: False, timeout=0.3)
    bar = win.findChild(QObject, "gridScrollBar")
    assert bar is not None and bar.property("width") >= 12  # always shown, wide enough to drag
    assert bar.property("visible") == (bar.property("size") < 1)
    select_all = win.findChild(QObject, "selectAllButton")
    QMetaObject.invokeMethod(select_all, "click")
    assert controller.selectedCount == controller.count
    QMetaObject.invokeMethod(select_all, "click")
    assert controller.selectedCount == 0
    fold = win.findChild(QObject, "collapseAllButton")
    QMetaObject.invokeMethod(fold, "click")
    wait_until(lambda: False, timeout=0.2)
    assert controller.allCollapsed
    QMetaObject.invokeMethod(fold, "click")
    wait_until(lambda: False, timeout=0.2)
    assert not controller.allCollapsed
    win.setProperty("section", "albums")
    wait_until(lambda: False, timeout=0.3)
    controller.toggleAlbumSection(controller.albumSections[0]["kind"])
    wait_until(lambda: False, timeout=0.2)
    controller.toggleAlbumSection(controller.albumSections[0]["kind"])
    win.setProperty("section", "timeline")
    wait_until(lambda: False, timeout=0.2)
    assert warnings == []


def test_app_icon_files_exist() -> None:
    from photolib.ui.main import asset

    assert asset("app.png").is_file()  # window icon
    assert asset("app.ico").is_file()  # exe icon (photolib.spec)


def test_viewer_tags_a_person_and_people_page_shows_it(controller: LibraryController) -> None:
    """Regression: a tag added from the viewer as a Person must show under People,
    also when a tag of that name already existed with another kind (e.g. from a folder)."""
    engine, win, warnings = _load(controller)
    photo = next(i for i in range(controller.count) if controller.details(i)["kind"] == "photo")
    win.setProperty("viewerIndex", photo)
    wait_until(lambda: False, timeout=0.3)
    kind = win.findChild(QObject, "viewerKind")
    assert kind is not None
    people = next(i for i, k in enumerate(controller.tagKinds) if k["key"] == "people")
    for name in ("Aai", "Diwali"):  # a new tag, and a folder tag that already exists as "other"/event
        kind.setProperty("currentIndex", people)
        assert kind.property("currentValue") == "people"
        tag_input = next(o for o in win.findChildren(QObject) if o.property("placeholderText") == "New tag")
        QMetaObject.invokeMethod(tag_input, "choose", Q_ARG("QVariant", name))
        wait_until(lambda: False, timeout=0.1)
    win.setProperty("viewerIndex", -1)
    QMetaObject.invokeMethod(win, "selectSection", Q_ARG("QVariant", "people"))
    wait_until(lambda: False, timeout=0.3)
    assert controller.albumKind == "people"
    names = [controller._albums.data(controller._albums.index(i), Qt.UserRole + 2)
             for i in range(controller._albums.rowCount())]
    assert "Aai" in names and "Diwali" in names, names
    assert warnings == []
    engine.deleteLater()


def test_thumbnails_kept_in_memory_within_budget(qapp, tmp_path: Path) -> None:
    from PySide6.QtGui import QImage

    from photolib.ui.image_provider import ThumbMemory, _load_thumb

    one = QImage(100, 100, QImage.Format.Format_RGB888)
    one.fill(0x336699)
    mem = ThumbMemory(max_bytes=one.sizeInBytes() * 3)
    for k in "abcd":
        mem.put(k, one)
    assert len(mem) == 3 and mem.get("a") is None  # oldest dropped
    mem.get("b")  # used: kept over "c"
    mem.put("e", one)
    assert mem.get("b") is not None and mem.get("c") is None
    # preload reads thumbnail files in the order given until the budget is used
    files = []
    for n in range(5):
        p = tmp_path / f"{n}.jpg"
        one.save(str(p))
        files.append((f"f{n}", p))
    mem2 = ThumbMemory(max_bytes=_load_thumb(files[0][1]).sizeInBytes() * 2)
    mem2.preload(files).join(10)
    assert mem2.get("f0") is not None and mem2.get("f1") is not None and mem2.get("f4") is None


def test_cancelled_thumbnail_job_never_runs(qapp) -> None:
    from PySide6.QtCore import QThreadPool
    from PySide6.QtGui import QImage

    from photolib.ui.image_provider import _Response

    pool = QThreadPool()
    pool.setMaxThreadCount(1)
    gate, ran = __import__("threading").Event(), []
    blocker = _Response(lambda: gate.wait(5) and QImage(), pool)  # keeps the only thread busy
    queued = _Response(lambda: ran.append(1) or QImage(), pool)
    finished = []
    queued.finished.connect(lambda: finished.append(1))
    queued.cancel()  # the tile scrolled away before its turn
    assert finished == [1]  # Qt still gets "finished"
    gate.set()
    pool.waitForDone(5000)
    QCoreApplication.processEvents()
    assert ran == [] and blocker is not None


def test_add_to_album_popup_makes_a_new_album(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    controller.toggleSelected(0)
    popup = win.findChild(QObject, "albumPicker")
    QMetaObject.invokeMethod(popup, "open")
    wait_until(lambda: popup.property("opened"), timeout=2)
    assert "WhatsApp" not in popup.property("matches").toVariant()  # sources are not albums to add to
    popup.setProperty("query", "Anniversary")
    wait_until(lambda: False, timeout=0.1)
    assert popup.property("canCreate")
    kind = win.findChild(QObject, "newAlbumKind")
    people = next(i for i, k in enumerate(controller.tagKinds) if k["key"] == "people")
    kind.setProperty("currentIndex", people)
    QMetaObject.invokeMethod(popup, "add", Q_ARG("QVariant", "Anniversary"), Q_ARG("QVariant", kind.property("currentValue")))
    wait_until(lambda: False, timeout=0.2)
    from photolib.core import tagging

    assert "Anniversary" in {a.name for a in tagging.list_albums(controller.library.conn, kind="people")}
    assert not popup.property("opened") and warnings == []
    engine.deleteLater()


def test_enter_in_add_to_album_picks_the_exact_name(controller: LibraryController) -> None:
    """Typing "Goa" + Enter adds to "Goa", not to a bigger album whose name contains it."""
    from photolib.core import tagging

    big = [controller.itemIdAt(i) for i in range(4)]
    tagging.add_tags(controller.library.conn, big, ["Goa trip"])
    controller._reload_tags()
    engine, win, warnings = _load(controller)
    popup = win.findChild(QObject, "albumPicker")
    field = next(o for o in popup.findChildren(QObject) if o.property("placeholderText") == "Find an album")
    for typed, expected in (("goa", "Goa"), ("Brand new", "Brand new")):
        controller.clearSelection()
        controller.toggleSelected(5)
        QMetaObject.invokeMethod(popup, "open")
        wait_until(lambda: popup.property("opened"), timeout=2)
        field.setProperty("text", typed)
        popup.setProperty("query", typed)
        QMetaObject.invokeMethod(field, "accepted")
        wait_until(lambda: False, timeout=0.2)
        assert expected in controller.details(5)["tags"], typed
        assert "Goa trip" not in controller.details(5)["tags"]
    assert warnings == []
    engine.deleteLater()


# ------------------------------------------------------------------ navigation


def _call(win, name: str, *args):
    QMetaObject.invokeMethod(win, name, *[Q_ARG("QVariant", a) for a in args])
    wait_until(lambda: False, timeout=0.15)


def _crumbs(win) -> list[str]:
    crumbs = win.property("crumbs")
    return [c["label"] for c in (crumbs.toVariant() if hasattr(crumbs, "toVariant") else crumbs)]


def test_back_and_forward_return_to_pages_albums_and_searches(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    home = _crumbs(win)
    assert home == [controller.libraryName]
    _call(win, "goSection", "people")
    _call(win, "openAlbum", "Diwali")
    assert win.property("inAlbum") and _crumbs(win) == [controller.libraryName, "People", "Diwali"]
    n_album = controller.count
    _call(win, "goFiltered", [], 2019, True)
    assert controller.untaggedOnly and controller.filterYear == 2019
    assert _crumbs(win)[-1] == controller.filterLabel
    _call(win, "goBack")
    assert win.property("inAlbum") and controller.count == n_album and not controller.untaggedOnly
    _call(win, "goBack")
    assert win.property("section") == "people" and not win.property("inAlbum")
    _call(win, "goForward")
    assert win.property("inAlbum") and win.property("albumName") == "Diwali"
    _call(win, "goForward")
    assert controller.untaggedOnly
    # following the first crumb goes home: everything, no album
    _call(win, "followCrumb", "home")
    assert _crumbs(win) == home and controller.filterLabel == "" and not win.property("inAlbum")
    assert warnings == []
    engine.deleteLater()


def test_leaving_videos_shows_photos_again(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    _call(win, "goSection", "videos")
    assert controller.kind == "video"
    _call(win, "goSection", "albums")
    _call(win, "goSection", "timeline")
    assert controller.kind == "all"
    _call(win, "goBack")
    _call(win, "goBack")
    assert win.property("section") == "videos" and controller.kind == "video"
    assert warnings == []
    engine.deleteLater()


def test_go_to_box_reaches_any_place(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    goto = win.findChild(QObject, "goTo")
    for text, check in (
        ("progress", lambda: win.property("section") == "progress"),
        ("goa", lambda: win.property("inAlbum") and win.property("albumName") == "Goa"),
        ("2019", lambda: controller.filterYear == 2019),
        ("untagged", lambda: controller.untaggedOnly),
    ):
        QMetaObject.invokeMethod(goto, "open")
        wait_until(lambda: goto.property("opened"), timeout=2)
        field = win.findChild(QObject, "goToField")
        field.setProperty("text", text)
        QMetaObject.invokeMethod(goto, "refresh")
        QMetaObject.invokeMethod(goto, "go", Q_ARG("QVariant", 0))
        wait_until(lambda: False, timeout=0.2)
        assert check(), text
    assert warnings == []
    engine.deleteLater()


def test_month_jump_and_show_in_timeline(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    _call(win, "openAlbum", "Goa")
    photo = 0
    item = controller.itemIdAt(photo)
    win.setProperty("viewerIndex", photo)
    wait_until(lambda: False, timeout=0.3)
    viewer = win.findChild(QObject, "showInTimeline")
    assert viewer is not None
    _call(win, "goItem", item)
    assert win.property("viewerIndex") == -1 and controller.filterLabel == "" and controller.indexOfItem(item) >= 0
    _call(win, "goMonth", "2019-10")
    assert win.property("section") == "timeline"
    assert warnings == []
    engine.deleteLater()


def test_progress_page_rows_open_their_photos(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    _call(win, "goSection", "progress")
    page = win.findChild(QObject, "progressPage")
    card = page.property("card")
    card = card.toVariant() if hasattr(card, "toVariant") else card
    assert card["total"] == controller.count
    year = next(y for y in card["years"] if y["year"] and y["untagged"])
    QMetaObject.invokeMethod(page, "openFiltered", Q_ARG("QVariant", []), Q_ARG("int", year["year"]), Q_ARG("bool", True))
    wait_until(lambda: False, timeout=0.2)
    assert win.property("section") == "timeline" and controller.count == year["untagged"]
    _call(win, "goBack")
    assert win.property("section") == "progress"
    assert warnings == []
    engine.deleteLater()


def test_every_page_loads_with_the_nav_bar(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    for name in ("timeline", "albums", "people", "places", "videos", "progress", "prints", "import", "backup", "tags", "settings"):
        _call(win, "goSection", name)
        assert win.property("section") == name
        assert win.findChild(QObject, "navBar").property("visible")
    QMetaObject.invokeMethod(win.findChild(QObject, "shortcutsPopup"), "open")
    wait_until(lambda: False, timeout=0.2)
    assert warnings == []
    engine.deleteLater()


# ------------------------------------------------------------------ settings page and save feedback


def _toast(win) -> tuple[str, bool]:
    t = win.findChild(QObject, "toast")
    return t.property("text"), t.property("ok")


def test_settings_page_says_what_was_saved(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    _call(win, "goSection", "settings")
    assert win.property("section") == "settings"
    assert _crumbs(win)[-1] == "Settings"
    page = win.findChild(QObject, "settingsPage")
    assert page.property("visible")

    # ignore list: Add saves, then says so beside the box and in the toast
    field = page.findChild(QObject, "ignoreField")
    field.setProperty("text", "Old Phone")
    QMetaObject.invokeMethod(field, "submit")
    wait_until(lambda: False, timeout=0.1)
    assert "Old Phone" in controller.tagIgnore
    assert field.property("status") == "✓ Added" and field.property("ok")
    assert field.property("text") == ""  # ready for the next one
    assert _toast(win)[1] and "Old Phone" in _toast(win)[0]
    # the same name again: nothing saved, and it says why
    field.setProperty("text", "old phone")
    QMetaObject.invokeMethod(field, "submit")
    wait_until(lambda: False, timeout=0.1)
    assert not field.property("ok") and "already" in field.property("status")
    assert field.property("text") == "old phone"  # kept, so it can be fixed

    # folder-name rule
    page.findChild(QObject, "ruleFrom").setProperty("text", "Diwali pics")
    page.findChild(QObject, "ruleTo").setProperty("text", "Diwali")
    QMetaObject.invokeMethod(page.findChild(QObject, "addRule"), "clicked")
    wait_until(lambda: False, timeout=0.1)
    assert page.findChild(QObject, "ruleStatus").property("text") == "✓ Rule saved"
    assert {"name": "Diwali pics", "tag": "Diwali"} in controller.tagRules
    assert _toast(win)[1] and "Diwali" in _toast(win)[0]
    page.findChild(QObject, "ruleFrom").setProperty("text", "Same")
    page.findChild(QObject, "ruleTo").setProperty("text", "same")
    QMetaObject.invokeMethod(page.findChild(QObject, "addRule"), "clicked")
    wait_until(lambda: False, timeout=0.1)
    assert page.findChild(QObject, "ruleStatus").property("text") == "The two names are the same."

    assert warnings == []
    engine.deleteLater()


def test_settings_is_in_the_go_to_box(controller: LibraryController) -> None:
    targets = controller.goToTargets("sett")
    assert any(t["kind"] == "section" and t["key"] == "settings" for t in targets)


def test_refused_change_shows_a_warning_toast(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    controller.notify("Couldn't save that.", False)
    wait_until(lambda: False, timeout=0.1)
    assert _toast(win) == ("Couldn't save that.", False)
    controller.notify("Saved")
    wait_until(lambda: False, timeout=0.1)
    assert _toast(win) == ("Saved", True)
    assert warnings == []
    engine.deleteLater()


def test_rename_drive_popup_saves_or_says_why(controller: LibraryController, tmp_path: Path) -> None:
    a, b = _drive(tmp_path, "usbA"), _drive(tmp_path, "usbB")
    engine, win, warnings = _load(controller, [a, b])
    bc = engine._backup
    assert bc.addDrive(str(a), "") == "" and bc.addDrive(str(b), "") == ""
    first, second = bc.drives[0], bc.drives[1]
    _call(win, "goSection", "backup")
    popup = win.findChild(QObject, "renameDrive")
    popup.setProperty("driveId", first["id"])
    QMetaObject.invokeMethod(popup, "openFor", Q_ARG("QVariant", first["label"]))
    assert wait_until(lambda: popup.property("opened"), timeout=2)
    edit = popup.findChild(QObject, "renameField")
    edit.setProperty("text", second["label"])  # taken: refused, popup stays open with the reason
    QMetaObject.invokeMethod(edit, "submit")
    wait_until(lambda: False, timeout=0.1)
    assert popup.property("opened") and "already called" in edit.property("status")
    edit.setProperty("text", "Blue WD")
    QMetaObject.invokeMethod(edit, "submit")
    assert wait_until(lambda: not popup.property("opened"), timeout=2)
    assert any(d["label"] == "Blue WD" for d in bc.drives)
    assert _toast(win) == ("Drive renamed to “Blue WD”", True)
    assert warnings == []
    engine.deleteLater()


def test_manage_tags_rename_popup(controller: LibraryController) -> None:
    engine, win, warnings = _load(controller)
    _call(win, "goSection", "tags")
    conn = controller._lib.conn
    tag_id = conn.execute("INSERT INTO tags(name, kind) VALUES ('Lonavala', 'place')").lastrowid
    conn.commit()
    popup = win.findChild(QObject, "renameTag")
    popup.setProperty("tagId", tag_id)
    QMetaObject.invokeMethod(popup, "openFor", Q_ARG("QVariant", "Lonavala"))
    assert wait_until(lambda: popup.property("opened"), timeout=2)
    edit = popup.findChild(QObject, "renameField")
    edit.setProperty("text", "   ")
    QMetaObject.invokeMethod(edit, "submit")
    wait_until(lambda: False, timeout=0.1)
    assert popup.property("opened") and edit.property("status") == "Give the tag a name."
    edit.setProperty("text", "Lonavala trip")
    QMetaObject.invokeMethod(edit, "submit")
    assert wait_until(lambda: not popup.property("opened"), timeout=2)
    assert conn.execute("SELECT name FROM tags WHERE id = ?", (tag_id,)).fetchone()[0] == "Lonavala trip"
    assert _toast(win)[1] and "Lonavala trip" in _toast(win)[0]
    assert warnings == []
    engine.deleteLater()
