"""Browse UI entry point: ``python -m photolib.ui.main [--library <root>]``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

QML_DIR = Path(__file__).resolve().parent / "qml"


def qml_dir() -> Path:
    if getattr(sys, "frozen", False):  # PyInstaller one-folder build
        return Path(sys._MEIPASS) / "photolib" / "ui" / "qml"  # type: ignore[attr-defined]
    return QML_DIR


def create_engine(controller, backup_controller=None):
    """Engine with the image providers and the ``library`` and ``backup`` context properties;
    QML not yet loaded. Without ``backup_controller`` one is made that polls the real drives."""
    from PySide6.QtQml import QQmlApplicationEngine

    from photolib.ui.backup_controller import BackupController
    from photolib.ui.image_provider import install_providers

    engine = QQmlApplicationEngine()
    engine._pool = install_providers(  # keep the pool alive with the engine
        engine, lambda item_id: controller.media_index.get(item_id), controller.library.root
    )
    engine._backup = backup_controller or BackupController(controller)
    engine.rootContext().setContextProperty("library", controller)
    engine.rootContext().setContextProperty("backup", engine._backup)
    return engine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="photolib-ui")
    parser.add_argument("--library", type=Path, help="library root (remembered for next time)")
    args = parser.parse_args(argv)

    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtGui import QFont
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtWidgets import QApplication, QFileDialog

    from photolib.core.db import Library
    from photolib.ui.models import LibraryController

    QQuickStyle.setStyle("FluentWinUI3")
    app = QApplication(sys.argv[:1])
    app.setOrganizationName("PhotoLibrary")
    app.setApplicationName("Photo Library")
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    app.setFont(QFont("Segoe UI Variable", 10))

    settings = QSettings()
    root = args.library or (Path(settings.value("library_root")) if settings.value("library_root") else None)
    if root is None or not root.is_dir():
        chosen = QFileDialog.getExistingDirectory(None, "Choose the photo library folder")
        if not chosen:
            return 1
        root = Path(chosen)
    settings.setValue("library_root", str(root))

    lib = Library.open(root)
    controller = LibraryController(lib)
    engine = create_engine(controller)
    engine.load(str(qml_dir() / "Main.qml"))
    if not engine.rootObjects():
        return 1
    code = app.exec()
    # A sync or verify still running stops after its current file.
    engine._backup.stop()
    engine._backup.wait(30)
    # Let in-flight thumbnail jobs finish before the providers they use go away.
    engine._pool.clear()
    engine._pool.waitForDone(10_000)
    del engine
    lib.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
