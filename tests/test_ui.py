"""Browse UI: controller, image providers, and the real QML loading cleanly (offscreen)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QSize  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

from photolib.core.config import ImportConfig  # noqa: E402
from photolib.core.db import Library  # noqa: E402
from photolib.core.importer import execute_plan, plan_import  # noqa: E402
from photolib.ui.image_provider import FullImageProvider, ThumbProvider  # noqa: E402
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
    controller.hideWhatsApp = True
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


def _load(controller: LibraryController):
    engine = create_engine(controller)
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
    win.setProperty("section", "videos")
    win.setProperty("section", "albums")
    win.setProperty("section", "timeline")
    for _ in range(20):
        QCoreApplication.processEvents()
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
