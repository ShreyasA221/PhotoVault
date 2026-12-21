"""Browse UI entry point: ``python -m photolib.ui.main [--library <root>]``."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

QML_DIR = Path(__file__).resolve().parent / "qml"


def qml_dir() -> Path:
    if getattr(sys, "frozen", False):  # PyInstaller one-folder build
        return Path(sys._MEIPASS) / "photolib" / "ui" / "qml"  # type: ignore[attr-defined]
    return QML_DIR


def asset(name: str) -> Path:
    return qml_dir().parent / "assets" / name


def create_engine(controller, backup_controller=None, import_controller=None, app_settings=None,
                  print_controller=None):
    """Engine with the image providers and the ``library``, ``backup``, ``importer``, ``prints``
    and ``appSettings`` context properties; QML not yet loaded. Controllers not given are made here
    (the backup one then polls the real drives)."""
    from PySide6.QtQml import QQmlApplicationEngine

    from photolib.ui.app_settings import AppSettings
    from photolib.ui.backup_controller import BackupController
    from photolib.ui.image_provider import install_providers
    from photolib.ui.import_controller import ImportController
    from photolib.ui.print_controller import PrintController

    engine = QQmlApplicationEngine()
    engine._pool = install_providers(  # keep the pool alive with the engine
        engine, lambda item_id: controller.media_index.get(item_id), controller.library.root
    )
    engine._library = controller  # bindings read it: it must outlive the QML (see dispose_engine)
    engine._backup = backup_controller or BackupController(controller)
    engine._importer = import_controller or ImportController(controller)
    engine._settings = app_settings or AppSettings(controller.library.root)
    engine._prints = print_controller or PrintController(controller)
    ctx = engine.rootContext()
    ctx.setContextProperty("library", controller)
    ctx.setContextProperty("backup", engine._backup)
    ctx.setContextProperty("importer", engine._importer)
    ctx.setContextProperty("appSettings", engine._settings)
    ctx.setContextProperty("prints", engine._prints)
    _live_engines.append(engine)
    return engine


_live_engines: list = []


def dispose_engine(engine) -> None:
    """Destroy the QML before the engine and the Python controllers its bindings read; left to
    interpreter shutdown, the order is arbitrary and every binding logs "Cannot read property
    ... of null"."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent

    if engine in _live_engines:
        _live_engines.remove(engine)
    if not shiboken6.isValid(engine):  # already deleted by its owner
        return
    for root in engine.rootObjects():
        if hasattr(root, "close"):
            root.close()
        root.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()
    if shiboken6.isValid(engine):  # its owner may have queued it for deletion already
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def dispose_all_engines() -> None:
    for engine in list(_live_engines):
        dispose_engine(engine)


def pick_library(libraries) -> Path | None:
    """Show the library picker; the chosen folder, or None if it was closed."""
    from PySide6.QtCore import QCoreApplication, QEventLoop
    from PySide6.QtQml import QQmlApplicationEngine

    from photolib.ui.picker import PickerController

    app = QCoreApplication.instance()
    # Closing the picker must not quit the app before the library window opens.
    app.setQuitOnLastWindowClosed(False)
    picker = PickerController(libraries)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("picker", picker)
    engine.load(str(qml_dir() / "LibraryPicker.qml"))
    if not engine.rootObjects():
        return None
    window = engine.rootObjects()[0]
    loop = QEventLoop()
    picker.chosen.connect(lambda _path: loop.quit())
    window.visibleChanged.connect(lambda visible: visible or loop.quit())  # closed
    loop.exec()
    window.close()
    window.deleteLater()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, 0)
    app.setQuitOnLastWindowClosed(True)
    return picker.choice


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="photolib-ui")
    parser.add_argument("--library", type=Path, help="open this library (no picker)")
    parser.add_argument("--check", type=Path, metavar="REPORT",
                        help=argparse.SUPPRESS)  # packaging smoke test: load the UI offscreen, write warnings, exit
    args = parser.parse_args(argv)
    if args.check:
        if not args.library:
            parser.error("--check needs --library")
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtGui import QFont
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtWidgets import QApplication

    from photolib.core.db import Library
    from photolib.ui.models import LibraryController

    QQuickStyle.setStyle("FluentWinUI3")
    app = QApplication(sys.argv[:1])
    app.setOrganizationName("PhotoLibrary")
    app.setApplicationName("Photo Library")
    from PySide6.QtGui import QIcon

    app.setWindowIcon(QIcon(str(asset("app.png"))))  # placeholder: packaging/make_icon.py
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    app.setFont(QFont("Segoe UI Variable", 10))

    from photolib.ui.library_list import LibraryList

    libraries = LibraryList(QSettings())
    root = args.library or pick_library(libraries)
    if root is None:
        return 0  # the picker was closed
    from photolib.core.lock import LibraryBusy, LibraryLock

    try:
        lock = LibraryLock(root).acquire()  # held until the app exits
    except LibraryBusy as exc:
        if args.check:
            args.check.write_text(f"WARNING {exc}\n", encoding="utf-8")
        else:
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.warning(None, "Photo Library", str(exc))
        return 1
    if not args.check:
        libraries.opened(root)

    lib = Library.open(root)
    controller = LibraryController(lib)
    engine = create_engine(controller)
    warnings: list[str] = []
    engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
    engine.load(str(qml_dir() / "Main.qml"))
    if args.check:
        return _self_check(app, engine, lib, args.check, warnings)
    if not engine.rootObjects():
        return 1
    code = app.exec()
    # A sync, verify or import still running stops after its current file.
    engine._backup.stop()
    engine._importer.shutdown()
    engine._prints.shutdown()
    engine._backup.wait(30)
    engine._prints.wait(30)
    # Let in-flight thumbnail jobs finish before the providers they use go away.
    engine._pool.clear()
    engine._pool.waitForDone(10_000)
    dispose_engine(engine)
    del engine
    lib.close()
    lock.release()
    return code


def _self_check(app, engine, lib, report: Path, warnings: list[str]) -> int:
    """Open every screen offscreen and write what went wrong (frozen-build smoke test)."""
    import time

    from photolib.core import thumbs
    from photolib.core.metadata import find_exiftool
    from photolib.core.config import ImportConfig

    def pump(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    lines = []
    roots = engine.rootObjects()
    if roots:
        for section in ("timeline", "videos", "albums", "people", "places", "tags", "backup", "import", "prints",
                        "timeline"):
            roots[0].setProperty("section", section)
            pump(0.3)
        if engine._importer.dumpEntries:
            engine._importer.scan()
            end = time.monotonic() + 120
            while engine._importer.step == "scanning" and time.monotonic() < end:
                pump(0.1)
            lines.append(f"scan: {engine._importer.step} {engine._importer.message}")
            roots[0].setProperty("section", "import")
            pump(0.5)
            engine._importer.cancel()
    else:
        lines.append("Main.qml did not load")
    lines.append(f"exiftool: {find_exiftool(ImportConfig())}")
    lines.append(f"ffmpeg: {thumbs.find_ffmpeg()}")
    lines.append(f"items: {lib.conn.execute('SELECT COUNT(*) FROM items').fetchone()[0]}")
    lines += [f"WARNING {w}" for w in warnings]
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    engine._importer.shutdown()
    engine._prints.shutdown()
    engine._backup.stop()
    engine._pool.waitForDone(10_000)
    return 0 if roots and not warnings else 1


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()  # hashing worker processes in the frozen .exe
    sys.exit(main())
