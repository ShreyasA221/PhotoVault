"""Tag editing (CLAUDE.md §6): bulk tagging, remove, rename, merge, kinds, albums, autocomplete."""

from __future__ import annotations

import pytest

from photolib.core import browse, tagging
from photolib.core.browse import BrowseFilter
from photolib.core.db import Library
from photolib.core.importer import undo_import


def ids(lib: Library, f: BrowseFilter) -> list[int]:
    return [i.id for i in browse.query_items(lib.conn, f)]


def tag_names(lib: Library, item_id: int) -> set[str]:
    return set(browse.item_details(lib.conn, item_id)["tags"])


def tag_id(lib: Library, name: str) -> int:
    return lib.conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()[0]


def test_bulk_add_and_remove(imported: Library) -> None:
    goa = ids(imported, BrowseFilter(tags=("Goa",)))
    added = tagging.add_tags(imported.conn, goa, ["Shreyas", " shreyas ", "Beach  trip"])
    assert added == ["Shreyas", "Beach trip"]  # tidied, no case-only repeats
    assert ids(imported, BrowseFilter(tags=("Shreyas", "Goa"))) == goa
    # existing tag keeps its spelling; adding twice is harmless
    tagging.add_tags(imported.conn, goa, ["GOA"])
    assert imported.conn.execute("SELECT COUNT(*) FROM tags WHERE name = 'Goa'").fetchone()[0] == 1
    tagging.remove_tag(imported.conn, goa[:1], tag_id(imported, "Shreyas"))
    assert ids(imported, BrowseFilter(tags=("Shreyas",))) == goa[1:]
    row = imported.conn.execute(
        "SELECT source FROM item_tags WHERE tag_id = ?", (tag_id(imported, "Beach trip"),)).fetchone()
    assert row == ("manual",)


def test_bulk_tag_reaches_the_paired_raw(imported: Library) -> None:
    jpg = imported.conn.execute(
        "SELECT id, paired_raw_id FROM items WHERE rel_path LIKE '%20191027_183205.jpg'").fetchone()
    tagging.add_tags(imported.conn, [jpg[0]], ["Lanterns"])
    assert "Lanterns" in tag_names(imported, jpg[1])
    tagging.remove_tag(imported.conn, [jpg[0]], tag_id(imported, "Lanterns"))
    assert "Lanterns" not in tag_names(imported, jpg[1])


def test_rename_and_rename_into_existing_merges(imported: Library) -> None:
    tagging.rename_tag(imported.conn, tag_id(imported, "Goa"), "Goa trip")
    assert ids(imported, BrowseFilter(tags=("Goa trip",)))
    tagging.rename_tag(imported.conn, tag_id(imported, "Goa trip"), "goa trip")  # case-only change
    assert imported.conn.execute("SELECT name FROM tags WHERE name = 'goa trip'").fetchone() == ("goa trip",)
    before = set(ids(imported, BrowseFilter(tags=("Diwali",)))) | set(ids(imported, BrowseFilter(tags=("Diwali pics",))))
    result = tagging.rename_tag(imported.conn, tag_id(imported, "Diwali pics"), "DIWALI")
    assert result == tag_id(imported, "Diwali")  # merged into the existing tag
    assert set(ids(imported, BrowseFilter(tags=("Diwali",)))) == before
    assert imported.conn.execute("SELECT COUNT(*) FROM tags WHERE name = 'Diwali pics'").fetchone()[0] == 0
    with pytest.raises(ValueError):
        tagging.rename_tag(imported.conn, tag_id(imported, "Pune"), "   ")


def test_merge_keeps_undo_working(imported: Library) -> None:
    """Merging moves tag links; undoing the import afterwards still cleans up."""
    target = tag_id(imported, "Diwali")
    tagging.merge_tags(imported.conn, [tag_id(imported, "Diwali pics"), tag_id(imported, "Backup")], target)
    assert imported.conn.execute("SELECT COUNT(*) FROM tags WHERE name IN ('Diwali pics', 'Backup')").fetchone()[0] == 0
    import_id = imported.conn.execute("SELECT id FROM imports").fetchone()[0]
    assert undo_import(imported, import_id).errors == []
    assert imported.conn.execute("SELECT COUNT(*) FROM item_tags").fetchone()[0] == 0


def test_kinds_delete_and_albums(imported: Library) -> None:
    tagging.set_kind(imported.conn, tag_id(imported, "Diwali"), "event")
    tagging.set_kind(imported.conn, tag_id(imported, "Pune"), "place")
    tagging.add_tags(imported.conn, ids(imported, BrowseFilter(tags=("Diwali",))), ["Shreyas"], kind="people")
    with pytest.raises(ValueError):
        tagging.set_kind(imported.conn, tag_id(imported, "Pune"), "planet")

    albums = {a.name: a for a in tagging.list_albums(imported.conn)}
    d = albums["Diwali"]
    assert (d.kind, d.count, d.span) == ("event", 2, "Oct 2019")
    assert len(d.cover_ids) == 2  # up to 3 cover photos, newest first
    assert albums["Shreyas"].kind == "people"
    assert albums["WhatsApp"].kind == "source" and albums["WhatsApp"].span == "Mar 2021"
    assert albums["Old stuff"].span == "Jun 2015"  # the undated item doesn't widen the range
    assert [a.name for a in tagging.list_albums(imported.conn, kind="place")] == ["Pune"]
    assert [a.name for a in tagging.list_albums(imported.conn, query="DIW")] == ["Diwali", "Diwali pics"]
    counts = tagging.kind_counts(imported.conn)
    assert counts["event"] == 1 and counts["people"] == 1 and counts["place"] == 1
    assert counts["all"] == sum(counts[k] for k in ("event", "people", "place", "other", "source"))

    tagging.delete_tag(imported.conn, tag_id(imported, "Old stuff"))
    assert "Old stuff" not in {a.name for a in tagging.list_albums(imported.conn)}
    assert len(ids(imported, BrowseFilter())) == 13  # files and items are untouched


def test_autocomplete_and_merge_suggestions(imported: Library) -> None:
    assert tagging.suggest(imported.conn, "di")[:2] == ["Diwali", "Diwali pics"]
    assert tagging.suggest(imported.conn, "une") == ["Pune"]  # contains, after prefix matches
    assert tagging.suggest(imported.conn, "") [:1] and len(tagging.suggest(imported.conn, "", limit=3)) == 3
    assert tagging.suggest(imported.conn, "di", exclude=["diwali"])[0] == "Diwali pics"
    assert ["Diwali", "Diwali pics"] in tagging.library_merge_suggestions(imported.conn)


def test_span_format() -> None:
    assert tagging.format_span("2018-12-01T10:00:00", "2018-12-30T10:00:00") == "Dec 2018"
    assert tagging.format_span("2018-01-01T10:00:00", "2018-12-30T10:00:00") == "2018"
    assert tagging.format_span("2014-01-01T10:00:00", "2025-12-30T10:00:00") == "2014–2025"
    assert tagging.format_span(None, None) == ""


def test_list_tags_for_manage_screen(imported: Library) -> None:
    tagging.add_tags(imported.conn, [], ["Empty tag"])  # no items
    rows = {t.name: t for t in tagging.list_tags(imported.conn)}
    assert rows["Empty tag"].count == 0
    assert rows["Diwali"].count == 2 and rows["Diwali"].kind == "other"
    assert rows["WhatsApp"].kind == "source"
    assert list(rows) == sorted(rows, key=str.casefold)
