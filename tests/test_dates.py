from __future__ import annotations

from datetime import datetime

import pytest

from photolib.core.dates import (
    date_from_filename,
    date_from_folders,
    parse_exif_datetime,
    resolve_date,
)
from photolib.core.metadata import Meta


@pytest.mark.parametrize(
    ("name", "expected", "has_time"),
    [
        ("IMG_20191027_183205.jpg", datetime(2019, 10, 27, 18, 32, 5), True),
        ("VID_20191027_183205.mp4", datetime(2019, 10, 27, 18, 32, 5), True),
        ("PXL_20191027_183205123.jpg", datetime(2019, 10, 27, 18, 32, 5), True),
        ("PXL_20191027_183205123.MP.jpg", datetime(2019, 10, 27, 18, 32, 5), True),
        ("IMG-20210304-WA0012.jpg", datetime(2021, 3, 4), False),
        ("VID-20210304-WA0003.mp4", datetime(2021, 3, 4), False),
        ("Screenshot_20200101-101010.png", datetime(2020, 1, 1, 10, 10, 10), True),
        ("Screenshot_2020-01-01-10-10-10-123_com.app.png", datetime(2020, 1, 1, 10, 10, 10), True),
        ("Screenshot 2020-01-01 at 10.10.10.png", datetime(2020, 1, 1, 10, 10, 10), True),
        ("WhatsApp Image 2021-03-04 at 18.32.05.jpeg", datetime(2021, 3, 4, 18, 32, 5), True),
        ("20191027_183205.jpg", datetime(2019, 10, 27, 18, 32, 5), True),
        ("IMG20191027183205.jpg", datetime(2019, 10, 27, 18, 32, 5), True),
        ("2019-10-27 family.jpg", datetime(2019, 10, 27), False),
    ],
)
def test_date_from_filename(name: str, expected: datetime, has_time: bool) -> None:
    assert date_from_filename(name) == (expected, has_time)


@pytest.mark.parametrize(
    "name",
    [
        "DSC01234.JPG",
        "C0001.MP4",
        "IMG_1234.HEIC",
        "scan001.jpg",
        "IMG_20191327_183205.jpg",  # month 13
        "IMG_20190230_120000.jpg",  # 30 Feb
        "123420191027999.jpg",  # digits glued on both sides
    ],
)
def test_date_from_filename_none(name: str) -> None:
    assert date_from_filename(name) is None


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        (["Oct 2019 Goa"], (datetime(2019, 10, 1), "month")),
        (["October-2019"], (datetime(2019, 10, 1), "month")),
        (["2019 Oct Goa"], (datetime(2019, 10, 1), "month")),
        (["2019-10 Goa"], (datetime(2019, 10, 1), "month")),
        (["2019 Diwali"], (datetime(2019, 1, 1), "year")),
        (["Family", "2019-10-27 Diwali"], (datetime(2019, 10, 27), "day")),
        # deepest folder wins
        (["2018", "Goa Oct 2019"], (datetime(2019, 10, 1), "month")),
        (["Family", "Diwali"], None),
        (["100MSDCF"], None),
    ],
)
def test_date_from_folders(parts: list[str], expected: tuple[datetime, str] | None) -> None:
    assert date_from_folders(parts) == expected


def test_parse_exif_datetime() -> None:
    assert parse_exif_datetime("2019:10:27 18:32:05") == datetime(2019, 10, 27, 18, 32, 5)
    assert parse_exif_datetime("2019:10:27 18:32:05+05:30") == datetime(2019, 10, 27, 18, 32, 5)
    assert parse_exif_datetime("0000:00:00 00:00:00") is None
    assert parse_exif_datetime("    :  :     :  :  ") is None
    assert parse_exif_datetime("") is None


NOW = datetime(2026, 12, 21, 12, 0, 0)
MTIME = datetime(2016, 4, 5, 6, 7, 8).timestamp()


def test_resolve_prefers_metadata_over_filename() -> None:
    meta = Meta(taken_at=datetime(2019, 10, 27, 18, 32, 5), taken_source="exif")
    r = resolve_date(meta, "IMG_20200101_000000.jpg", ["2018 Goa"], MTIME, now=NOW)
    assert (r.taken_at, r.source, r.confidence) == (datetime(2019, 10, 27, 18, 32, 5), "exif", "high")


def test_resolve_filename_then_folder_then_mtime() -> None:
    empty = Meta()
    r = resolve_date(empty, "IMG_20200101_101010.jpg", ["2018 Goa"], MTIME, now=NOW)
    assert (r.source, r.confidence) == ("filename", "high")
    r = resolve_date(empty, "IMG-20210304-WA0012.jpg", [], MTIME, now=NOW)
    assert (r.taken_at, r.source, r.confidence) == (datetime(2021, 3, 4), "filename", "medium")
    r = resolve_date(empty, "beach.jpg", ["Oct 2019 Goa"], MTIME, now=NOW)
    assert (r.taken_at, r.source, r.confidence) == (datetime(2019, 10, 1), "folder", "medium")
    r = resolve_date(empty, "beach.jpg", ["2019 Diwali"], MTIME, now=NOW)
    assert (r.taken_at, r.source, r.confidence) == (datetime(2019, 1, 1), "folder", "low")
    r = resolve_date(empty, "beach.jpg", ["Misc"], MTIME, now=NOW)
    assert (r.taken_at, r.source, r.confidence) == (datetime(2016, 4, 5, 6, 7, 8), "mtime", "low")


def test_resolve_implausible_dates_become_undated() -> None:
    fat_epoch = datetime(1980, 1, 1).timestamp()
    r = resolve_date(Meta(), "scan.jpg", [], fat_epoch, now=NOW)
    assert (r.taken_at, r.source, r.confidence) == (None, None, None)
    future = Meta(taken_at=datetime(2031, 1, 1), taken_source="exif")
    r = resolve_date(future, "scan.jpg", [], fat_epoch, now=NOW)
    assert r.taken_at is None
