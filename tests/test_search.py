"""Combined search (CLAUDE.md §6): tags with AND, text, date range, year, kind, source, untagged."""

from __future__ import annotations

from pathlib import Path

from photolib.core import browse, saved
from photolib.core.browse import BrowseFilter
from photolib.core.db import Library


def names(lib: Library, f: BrowseFilter) -> list[str]:
    return sorted(Path(i.rel_path).name for i in browse.query_items(lib.conn, f))


def test_tags_combine_with_and_case_insensitive(imported: Library) -> None:
    assert names(imported, BrowseFilter(tags=("diwali",))) == ["20191027_183205.jpg", "20191027_183205_2.jpg"]
    assert names(imported, BrowseFilter(tags=("Family", "Goa"))) == []
    assert names(imported, BrowseFilter(tags=("Goa",))) == ["20191001_000000.jpg", "20191028_091500.jpg"]
    assert names(imported, BrowseFilter(tags=("WhatsApp", "Goa"))) == []
    assert names(imported, BrowseFilter(tags=("no such tag",))) == []


def test_text_matches_original_names_and_paths(imported: Library) -> None:
    # the original file name and relative path are searchable
    assert names(imported, BrowseFilter(text="DSC01235")) == ["20191027_183205_2.jpg"]
    assert names(imported, BrowseFilter(text="old stuff")) == ["20150601_120000.jpg", "scan002.jpg"]
    assert names(imported, BrowseFilter(text="100%")) == []  # LIKE wildcards are literal


def test_dates_year_kind_source_untagged(imported: Library) -> None:
    assert names(imported, BrowseFilter(year=2021)) == ["20210304_WA0003.mp4", "20210304_WA0012.jpg"]
    assert names(imported, BrowseFilter(date_from="2020-01-01", date_to="2020-02-02")) == [
        "20200101_101010.png", "20200105_100000.jpg", "20200202_101010.mp4",
    ]
    assert names(imported, BrowseFilter(year=2021, kind="video")) == ["20210304_WA0003.mp4"]
    no_camera_no_wa = BrowseFilter(hidden_sources=("Camera", "WhatsApp"))
    assert "20191027_183205.jpg" not in names(imported, no_camera_no_wa)
    assert "20200202_101010.mp4" in names(imported, no_camera_no_wa)  # Phone stays
    # "" stands for files with no known source
    assert "20191001_000000.jpg" not in names(imported, BrowseFilter(hidden_sources=("",)))
    # untagged: no tags apart from the automatic source tags
    assert names(imported, BrowseFilter(untagged=True)) == [
        "20191027_190000.mp4", "20200101_101010.png", "20200202_101010.mp4", "20210304_WA0003.mp4", "20210304_WA0012.jpg",
    ]


def test_filter_round_trips_and_describes(imported: Library) -> None:
    f = BrowseFilter(kind="photo", tags=("Diwali", "Pune"), text="DSC", year=2019,
                     date_from="2019-10-01", date_to="2019-10-31", untagged=False,
                     hidden_sources=("WhatsApp",), sort="taken_asc")
    assert BrowseFilter.from_json(f.to_json()) == f
    assert BrowseFilter.from_json("{}") == BrowseFilter()
    assert BrowseFilter.from_json('{"kind": "bogus", "extra": 1}') == BrowseFilter()
    assert f.is_search and not BrowseFilter(sort="name").is_search
    assert BrowseFilter(tags=("Shreyas", "Diwali")).describe() == "Shreyas + Diwali"
    assert BrowseFilter(text="goa", year=2019).describe() == "“goa” · 2019"


def test_saved_searches(imported: Library) -> None:
    conn = imported.conn
    f = BrowseFilter(tags=("Diwali",))
    sid = saved.save(conn, "All Diwali", f)
    saved.save(conn, "Untagged", BrowseFilter(untagged=True))
    assert [(s.name, s.filter) for s in saved.list_all(conn)] == [
        ("All Diwali", f), ("Untagged", BrowseFilter(untagged=True)),
    ]
    # saving under an existing name replaces it
    saved.save(conn, "all diwali", BrowseFilter(tags=("Diwali", "Pune")))
    assert len(saved.list_all(conn)) == 2
    assert saved.get(conn, sid).filter.tags == ("Diwali", "Pune")
    saved.rename(conn, sid, "Diwali in Pune")
    saved.delete(conn, saved.list_all(conn)[1].id)
    assert [s.name for s in saved.list_all(conn)] == ["Diwali in Pune"]
