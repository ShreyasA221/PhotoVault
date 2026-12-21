"""Milestone 6: print queue in the UI (P key, badges, filters, queue page, pick mode)."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QMetaObject, QObject, Qt  # noqa: E402

from photolib.core import printing  # noqa: E402
from photolib.ui.models import LibraryController, TimelineModel  # noqa: E402
from photolib.ui.print_controller import PrintController  # noqa: E402
from tests.test_ui import _load, controller, qapp, wait_until  # noqa: E402,F401


def _index(c: LibraryController, filename: str) -> int:
    return next(i for i in range(c.count) if c.details(i)["filename"] == filename)


def _tile(c: LibraryController, index: int) -> dict:
    row = c.rowForItem(index)
    return next(t for t in c.timeline.data(c.timeline.index(row), TimelineModel.Tiles) if t["index"] == index)


def test_p_key_queue_badges_and_add_again(controller: LibraryController) -> None:  # noqa: F811
    c = controller
    notices, asked = [], []
    c.printNotice.connect(notices.append)
    c.printAgainAsked.connect(lambda ids, q: asked.append((list(ids), q)))
    i = _index(c, "20191027_183205.jpg")
    assert _tile(c, i)["print"] == ""
    c.togglePrint(i)
    assert _tile(c, i)["print"] == "queued" and c.printQueueCount == 1
    assert notices[-1] == "Added to the print queue"
    assert c.details(i)["printText"] == "In the print queue"
    c.togglePrint(i)
    assert _tile(c, i)["print"] == "" and c.printQueueCount == 0
    # selection with a video in it: the photos are queued, the video is refused
    video = next(n for n in range(c.count) if c.kindAt(n) == "video")
    c.toggleSelected(i)
    c.toggleSelected(video)
    c.togglePrint(-1)
    assert c.printQueueCount == 1 and "Videos can't be printed" in notices[-1]
    assert _tile(c, video)["print"] == ""
    c.clearSelection()
    # export, collect, then P again asks first
    printing.export(c.library)
    printing.mark_printed(c.library.conn)
    c.refresh_print_states()
    assert _tile(c, i)["print"] == "printed"
    assert c.details(i)["printText"].startswith("Printed on ")
    c.togglePrint(i)
    assert asked and asked[-1][0] == [c.itemIdAt(i)] and asked[-1][1].startswith("Printed on ")
    assert c.printQueueCount == 0
    c.printAgain(asked[-1][0])
    assert c.printQueueCount == 1 and _tile(c, i)["print"] == "queued"
    assert "printed before on" in c.details(i)["printText"]


def test_print_filter(controller: LibraryController) -> None:  # noqa: F811
    c = controller
    c.togglePrint(_index(c, "20191027_183205.jpg"))
    c.printFilter = "queued"
    assert c.count == 1 and c.extraFilterCount == 1 and "in print queue" in c.statusText
    c.printFilter = "not_printed"
    assert c.count == 10 and all(c.kindAt(n) != "video" for n in range(c.count))
    c.printFilter = "bogus"  # ignored
    assert c.printFilter == "not_printed"
    c.clearSearch()
    assert c.printFilter == "" and c.count == 13


def test_print_controller_export_mark_and_clear(controller: LibraryController, tmp_path: Path) -> None:  # noqa: F811
    c = controller
    pc = PrintController(c)
    offers = []
    pc.offerClear.connect(offers.append)
    for name in ("20191027_183205.jpg", "20210304_WA0012.jpg"):
        c.togglePrint(_index(c, name))
    assert pc.queuedCount == 2 and pc.lowResCount == 2  # the generated samples are tiny
    assert pc.entries.rowCount() == 2
    assert "outside the Library" in pc.setPrintFolder(str(c.library.root / "Library" / "x"))
    assert pc.setPrintFolder("relative") != ""
    dest = tmp_path / "lab"
    assert pc.setPrintFolder(QUrlString(dest)) == "" and Path(pc.printFolder) == dest
    pc.exportQueue()
    assert pc.busy
    assert wait_until(lambda: not pc.busy, timeout=30)
    assert "Exported 2 photos" in pc.message, pc.message
    assert pc.queuedCount == 0 and pc.exportedCount == 2 and c.printQueueCount == 0
    assert sorted(p.name for p in dest.iterdir()) == ["20191027_183205.jpg", "20210304_WA0012.jpg"]
    assert pc.markPrinted() == 2 and offers == [2]
    pc.clearCopies()
    assert list(dest.iterdir()) == [] and "Removed 2" in pc.message
    assert pc.setPrintFolder("") == "" and pc.printFolderIsDefault


def QUrlString(p: Path) -> str:  # noqa: N802 - what a QML FolderDialog hands over
    from PySide6.QtCore import QUrl

    return QUrl.fromLocalFile(str(p)).toString()


def test_remove_from_queue(controller: LibraryController) -> None:  # noqa: F811
    c = controller
    pc = PrintController(c)
    i = _index(c, "20191027_183205.jpg")
    c.togglePrint(i)
    pc.removeFromQueue(c.itemIdAt(i))
    assert pc.queuedCount == 0 and _tile(c, i)["print"] == ""


def test_qml_print_pages_load_without_warnings(controller: LibraryController) -> None:  # noqa: F811
    c = controller
    engine, win, warnings = _load(c)
    i = _index(c, "20191027_183205.jpg")
    c.togglePrint(i)
    for section in ("prints", "timeline"):
        win.setProperty("section", section)
        wait_until(lambda: False, timeout=0.2)
    # pick mode: P on the current photo, then Esc
    win.setProperty("pickIndex", i)
    wait_until(lambda: False, timeout=0.3)
    pick_state = win.findChild(QObject, "pickState")
    assert pick_state is not None and pick_state.property("visible")
    c.togglePrint(i)
    wait_until(lambda: False, timeout=0.1)
    assert not pick_state.property("visible")
    win.setProperty("pickIndex", -1)
    # viewer with the print section
    win.setProperty("viewerIndex", i)
    wait_until(lambda: False, timeout=0.3)
    text = win.findChild(QObject, "printText")
    assert text is not None and text.property("text") == "Not printed"
    win.setProperty("viewerIndex", -1)
    # the dialogs and the toast
    for name in ("printAgain", "clearCopies"):
        dlg = win.findChild(QObject, name)
        assert dlg is not None, name
        QMetaObject.invokeMethod(dlg, "open")
        wait_until(lambda: False, timeout=0.2)
        QMetaObject.invokeMethod(dlg, "close")
    c.printNotice.emit("Added to the print queue")
    QCoreApplication.processEvents()
    assert win.findChild(QObject, "toast").property("text") == "Added to the print queue"
    # print filter in the Filters popup
    c.printFilter = "printed"
    wait_until(lambda: False, timeout=0.2)
    c.clearSearch()
    wait_until(lambda: False, timeout=0.2)
    assert warnings == []
    engine.deleteLater()


def test_qml_key_p_in_pick_mode(controller: LibraryController) -> None:  # noqa: F811
    from PySide6.QtTest import QTest

    c = controller
    engine, win, warnings = _load(c)
    i = _index(c, "20191027_183205.jpg")
    win.setProperty("pickIndex", i)
    win.requestActivate()
    wait_until(lambda: False, timeout=0.3)
    QTest.keyClick(win, Qt.Key_P)
    assert wait_until(lambda: c.printQueueCount == 1, timeout=2)
    QTest.keyClick(win, Qt.Key_Right)
    wait_until(lambda: False, timeout=0.1)
    assert win.property("pickIndex") != i
    QTest.keyClick(win, Qt.Key_Escape)
    assert wait_until(lambda: win.property("pickIndex") == -1, timeout=2)
    assert warnings == []
    engine.deleteLater()
