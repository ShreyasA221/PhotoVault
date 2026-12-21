"""Several libraries on one computer: the list, the picker, names kept per library."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QSettings  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

from photolib.core.db import Library  # noqa: E402
from photolib.core.lock import LibraryLock  # noqa: E402
from photolib.ui.library_list import LAST_KEY, LibraryList, read_info  # noqa: E402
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


def _folder(tmp_path: Path, name: str) -> Path:
    d = tmp_path / name
    d.mkdir()
    return d


def test_create_two_libraries_with_their_own_names(qapp, tmp_path: Path, store: QSettings) -> None:
    picker = PickerController(LibraryList(store))
    assert picker.libraries == []
    mine, hers = _folder(tmp_path, "PhotoLibrary"), _folder(tmp_path, "Prajakta_PhotoLib")
    assert picker.create(str(mine), "") == ""
    assert picker.create(hers.as_uri(), "Prajakta") == ""  # FolderDialog gives file: URLs
    names = {r["name"] for r in picker.libraries}
    assert names == {"PhotoLibrary", "Prajakta"}  # unnamed: the folder name
    for d in (mine, hers):
        assert (d / ".photoapp" / "library.db").is_file() and (d / "Library").is_dir()
    # the name is stored in the library itself, not in the app settings
    assert read_info(hers) == ("Prajakta", 0)
    lib = Library.open(hers)
    assert LibraryController(lib).libraryName == "Prajakta"
    lib.close()


def test_open_marks_recent_and_refuses_a_library_open_elsewhere(qapp, tmp_path: Path, store: QSettings) -> None:
    libs = LibraryList(store)
    picker = PickerController(libs)
    a, b = _folder(tmp_path, "A"), _folder(tmp_path, "B")
    picker.create(str(a), "A")
    picker.create(str(b), "B")
    chosen: list[str] = []
    picker.chosen.connect(chosen.append)
    with LibraryLock(b):  # B is open in another window
        assert "already open" in picker.open(str(b))
        assert chosen == [] and picker.choice is None
    assert picker.open(str(a)) == "" and chosen == [str(a)] and picker.choice == a
    libs.opened(a)
    assert [k.name for k in libs.entries()][0] == "A"  # most recent first
    assert Path(store.value(LAST_KEY)) == a.resolve()


def test_add_existing_rename_and_forget(qapp, tmp_path: Path, store: QSettings) -> None:
    lib_dir = _folder(tmp_path, "Old")
    Library.open(lib_dir).close()
    picker = PickerController(LibraryList(store))
    assert "not a photo library" in picker.addExisting(str(_folder(tmp_path, "Plain")))
    assert picker.addExisting(str(lib_dir)) == ""
    assert picker.rename(str(lib_dir), "  Family  ") == ""
    assert picker.create(str(lib_dir), "Family photos") == ""  # naming an existing library works too
    assert [r["name"] for r in picker.libraries] == ["Family photos"]
    assert picker.rename(str(lib_dir), "Family") == ""
    assert [r["name"] for r in picker.libraries] == ["Family"]
    picker.forget(str(lib_dir))
    assert picker.libraries == [] and (lib_dir / ".photoapp" / "library.db").is_file()  # files untouched


def test_older_versions_last_library_is_kept(qapp, tmp_path: Path, store: QSettings) -> None:
    old = _folder(tmp_path, "PhotoLibrary")
    Library.open(old).close()
    store.setValue(LAST_KEY, str(old))
    assert [k.path for k in LibraryList(store).entries()] == [old]


def test_missing_folder_is_shown_but_not_openable(qapp, tmp_path: Path, store: QSettings) -> None:
    libs = LibraryList(store)
    libs.add(tmp_path / "unplugged")
    picker = PickerController(libs)
    row = picker.libraries[0]
    assert not row["available"] and "not found" in row["detail"]
    assert "not a photo library" in picker.open(row["path"])


def test_picker_qml_loads_without_warnings(qapp, tmp_path: Path, store: QSettings) -> None:
    picker = PickerController(LibraryList(store))
    picker.create(str(_folder(tmp_path, "Mine")), "Mine")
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
