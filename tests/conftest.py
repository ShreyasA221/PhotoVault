from __future__ import annotations

import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from photolib.core.config import ImportConfig
from tests.fixtures.generate import (
    make_file,
    make_image,
    make_mp4,
    make_sony_clip_xml,
)

IST = timezone(timedelta(hours=5, minutes=30))
SONY = {"make": "SONY", "model": "ILCE-6100"}


@pytest.fixture(autouse=True)
def _dispose_qml():
    """Tear down each test's QML windows before their controllers go away (else every binding
    logs "Cannot read property ... of null" when Python exits)."""
    yield
    import sys

    if "photolib.ui.main" in sys.modules:
        sys.modules["photolib.ui.main"].dispose_all_engines()


@pytest.fixture(scope="session", autouse=True)
def _isolated_app_settings(tmp_path_factory):
    """No test may read or write the real app settings (the Windows registry): every
    QSettings() goes to an .ini file in a temp folder instead."""
    from PySide6.QtCore import QSettings

    folder = tmp_path_factory.mktemp("qsettings")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    for scope in (QSettings.UserScope, QSettings.SystemScope):
        QSettings.setPath(QSettings.IniFormat, scope, str(folder))
    yield folder


@pytest.fixture
def cfg() -> ImportConfig:
    # Fixed time zone so video UTC -> local conversion is deterministic;
    # ExifTool off so tests run on the built-in readers everywhere.
    return ImportConfig(local_tz=IST, use_exiftool=False)


@pytest.fixture
def library_root(tmp_path: Path) -> Path:
    root = tmp_path / "PhotosLibrary" / "Home"  # a library in its collection folder
    root.mkdir(parents=True)
    return root


@pytest.fixture
def dump(library_root: Path) -> Path:
    d = library_root / "Inbox"
    d.mkdir()
    return d


# What each file in the sample dump should become (relative to the library root).
SAMPLE_EXPECTED: dict[str, str] = {
    "Family/2019 Diwali/Pune/DSC01234.JPG": "Photos/2019/2019-10/20191027_183205.jpg",
    "Family/2019 Diwali/Pune/DSC01234.ARW": "Photos/2019/2019-10/20191027_183205.arw",
    "Family/2019 Diwali/Pune/DSC01235.JPG": "Photos/2019/2019-10/20191027_183205_2.jpg",
    "Card2/DCIM/100MSDCF/DSC01234.JPG": "Photos/2020/2020-01/20200105_100000.jpg",
    "Oct 2019 Goa/IMG_20191028_091500.jpg": "Photos/2019/2019-10/20191028_091500.jpg",
    "Oct 2019 Goa/beach.jpg": "Photos/2019/2019-10/20191001_000000.jpg",
    "WhatsApp Images/IMG-20210304-WA0012.jpg": "Photos/2021/2021-03/20210304_WA0012.jpg",
    "WhatsApp Video/VID-20210304-WA0003.mp4": "Photos/2021/2021-03/20210304_WA0003.mp4",
    "DCIM/Camera/VID_20200202_101010.mp4": "Photos/2020/2020-02/20200202_101010.mp4",
    "Pictures/Screenshot_20200101-101010.png": "Photos/2020/2020-01/20200101_101010.png",
    "PRIVATE/M4ROOT/CLIP/C0001.MP4": "Photos/2019/2019-10/20191027_190000.mp4",
    "Old stuff/scan001.jpg": "Photos/2015/2015-06/20150601_120000.jpg",
    "Old stuff/scan002.jpg": "Photos/Undated/scan002.jpg",
    "कुटुंब/दिवाळी 2020/photo.jpg": "Photos/2020/2020-11/20201114_190000.jpg",
}
SAMPLE_SIDECARS = {
    "PRIVATE/M4ROOT/CLIP/C0001M01.XML": "Photos/2019/2019-10/20191027_190000.xml",
}
SAMPLE_DUPLICATES = {
    # duplicate -> the dump file it duplicates
    "Backup/Diwali pics/DSC01234.JPG": "Family/2019 Diwali/Pune/DSC01234.JPG",
}
SAMPLE_JUNK = [
    "Thumbs.db",
    "Family/desktop.ini",
    "PRIVATE/M4ROOT/MEDIAPRO.XML",
    "PRIVATE/M4ROOT/THMBNL/C0001T01.JPG",
]
SAMPLE_UNSUPPORTED = ["notes.txt"]


def build_sample_dump(dump: Path) -> None:
    pune = dump / "Family/2019 Diwali/Pune"
    make_image(pune / "DSC01234.JPG", datetime(2019, 10, 27, 18, 32, 5), **SONY)
    make_image(pune / "DSC01234.ARW", datetime(2019, 10, 27, 18, 32, 5), **SONY)
    make_image(pune / "DSC01235.JPG", datetime(2019, 10, 27, 18, 32, 5), **SONY)
    # Sony counter restarted on a new card: same original name, different photo
    make_image(dump / "Card2/DCIM/100MSDCF/DSC01234.JPG", datetime(2020, 1, 5, 10, 0, 0), **SONY)
    # Phone photo without EXIF: date from the file name
    make_image(dump / "Oct 2019 Goa/IMG_20191028_091500.jpg")
    # No EXIF, no date in the name: date from the folder name (month known)
    make_image(dump / "Oct 2019 Goa/beach.jpg", mtime=datetime(2023, 5, 5, 12, 0, 0))
    make_image(dump / "WhatsApp Images/IMG-20210304-WA0012.jpg")
    make_mp4(dump / "WhatsApp Video/VID-20210304-WA0003.mp4", None)
    # Phone video: QuickTime time is UTC, library time is local (IST)
    make_mp4(
        dump / "DCIM/Camera/VID_20200202_101010.mp4",
        datetime(2020, 2, 2, 4, 40, 10, tzinfo=timezone.utc),
    )
    make_image(dump / "Pictures/Screenshot_20200101-101010.png")
    # a6100 clip: no date in the MP4, date only in the XML sidecar
    clip = dump / "PRIVATE/M4ROOT/CLIP"
    make_mp4(clip / "C0001.MP4", None)
    make_sony_clip_xml(clip / "C0001M01.XML", datetime(2019, 10, 27, 19, 0, 0, tzinfo=IST))
    make_file(dump / "PRIVATE/M4ROOT/MEDIAPRO.XML", b"<MediaProfile/>")
    make_image(dump / "PRIVATE/M4ROOT/THMBNL/C0001T01.JPG")
    # Only the file's modified time to go on
    make_image(dump / "Old stuff/scan001.jpg", mtime=datetime(2015, 6, 1, 12, 0, 0))
    # FAT default date: not plausible -> Undated
    make_image(dump / "Old stuff/scan002.jpg", mtime=datetime(1980, 1, 1, 0, 0, 0))
    # Marathi folder names
    make_image(dump / "कुटुंब/दिवाळी 2020/photo.jpg", datetime(2020, 11, 14, 19, 0, 0))
    # Exact duplicate in another folder
    (dump / "Backup/Diwali pics").mkdir(parents=True)
    shutil.copy2(pune / "DSC01234.JPG", dump / "Backup/Diwali pics/DSC01234.JPG")
    # Junk and unsupported
    make_file(dump / "Thumbs.db")
    make_file(dump / "Family/desktop.ini")
    make_file(dump / "notes.txt", b"call grandma")


@pytest.fixture
def sample_dump(dump: Path) -> Path:
    build_sample_dump(dump)
    return dump


@pytest.fixture
def imported(sample_dump: Path, library_root: Path, cfg: ImportConfig):
    """A library with the sample dump imported."""
    from photolib.core.db import Library
    from photolib.core.importer import execute_plan, plan_import

    lib = Library.open(library_root)
    execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    yield lib
    lib.close()
