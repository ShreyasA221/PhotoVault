from __future__ import annotations

from pathlib import Path

import pytest

from photolib.core import browse
from photolib.core.browse import BrowseFilter
from photolib.core.config import ImportConfig
from photolib.core.db import Library
from photolib.core.importer import execute_plan, plan_import


@pytest.fixture
def imported(sample_dump: Path, library_root: Path, cfg: ImportConfig):
    lib = Library.open(library_root)
    execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    yield lib
    lib.close()


def names(items) -> list[str]:
    return [Path(i.rel_path).name for i in items]


def test_query_newest_first_hides_paired_raw(imported: Library) -> None:
    items = browse.query_items(imported.conn, BrowseFilter())
    assert len(items) == 13  # 14 imported, the RAW shows as one item with its JPG
    assert "20191027_183205.arw" not in names(items)
    jpg = next(i for i in items if i.rel_path.endswith("20191027_183205.jpg"))
    assert jpg.has_raw
    # newest first, undated last
    assert names(items)[0] == "20210304_WA0012.jpg"
    assert names(items)[-1] == "scan002.jpg"


def test_filters_and_sorts(imported: Library) -> None:
    conn = imported.conn
    videos = browse.query_items(conn, BrowseFilter(kind="video"))
    assert sorted(names(videos)) == ["20191027_190000.mp4", "20200202_101010.mp4", "20210304_WA0003.mp4"]
    assert videos[0].duration == 3.0
    photos = browse.query_items(conn, BrowseFilter(kind="photo"))
    assert all(i.kind != "video" for i in photos) and len(photos) == 10
    no_wa = browse.query_items(conn, BrowseFilter(hide_whatsapp=True))
    assert not any("_WA" in n for n in names(no_wa))
    oldest = browse.query_items(conn, BrowseFilter(sort="taken_asc"))
    assert names(oldest)[0] == "20150601_120000.jpg" and names(oldest)[-1] == "scan002.jpg"
    by_name = browse.query_items(conn, BrowseFilter(sort="name"))
    assert names(by_name) == sorted(names(by_name), key=str.casefold)


def test_build_rows_groups_months_and_wraps_columns(imported: Library) -> None:
    items = browse.query_items(imported.conn, BrowseFilter())
    rows = browse.build_rows(items, columns=4, month_tags=browse.month_tags(imported.conn))
    headers = [r for r in rows if r.kind == "header"]
    assert [h.title for h in headers] == [
        "March 2021", "November 2020", "February 2020", "January 2020",
        "October 2019", "June 2015", "Undated",
    ]
    oct19 = next(h for h in headers if h.title == "October 2019")
    assert oct19.meta == "Diwali · Family · 5 items"
    # every item appears in exactly one tile row, in order, at most 4 per row
    covered = []
    for r in rows:
        if r.kind == "tiles":
            assert 1 <= r.count <= 4
            covered.extend(range(r.start, r.start + r.count))
    assert covered == list(range(len(items)))
    assert browse.year_index(rows) == [
        (2021, 0), (2020, rows.index(headers[1])), (2019, rows.index(oct19)),
        (2015, rows.index(headers[5])), (None, rows.index(headers[6])),
    ]


def test_rows_without_date_sort_have_no_month_headers(imported: Library) -> None:
    items = browse.query_items(imported.conn, BrowseFilter(sort="name"))
    rows = browse.build_rows(items, columns=5, by_date=False)
    assert all(r.kind == "tiles" for r in rows)
    assert sum(r.count for r in rows) == len(items)


def test_item_details(imported: Library) -> None:
    jpg = next(i for i in browse.query_items(imported.conn, BrowseFilter())
               if i.rel_path.endswith("20191027_183205.jpg"))
    d = browse.item_details(imported.conn, jpg.id)
    assert d["filename"] == "20191027_183205.jpg"
    assert d["tags"] == ["Backup", "Camera", "Diwali", "Diwali pics", "Family", "Pune"]
    assert d["fromFolder"] == "Family \\ 2019 Diwali \\ Pune"
    rows = dict((r["label"], r["value"]) for r in d["details"])
    assert rows["Taken"] == "27 Oct 2019, 6:32:05 pm"
    assert rows["Date from"] == "Camera metadata"
    assert rows["Camera"] == "SONY ILCE-6100"
    assert rows["Original"] == "DSC01234.JPG + DSC01234.ARW"
    assert d["storedOn"] == [{"name": "This laptop", "status": "Original", "ok": True}]


def test_formatting() -> None:
    assert browse.format_duration(102.4) == "1:42"
    assert browse.format_duration(3725) == "1:02:05"
    assert browse.format_size(412 * 1024 * 1024) == "412 MB"
    assert browse.format_size(2048) == "2 KB"
    assert browse.format_taken("2019-10-27T18:32:05") == "27 Oct 2019, 6:32:05 pm"
    assert browse.format_taken("2019-10-27T00:00:00", "filename") == "27 Oct 2019"
    assert browse.format_taken(None) == "Unknown"
