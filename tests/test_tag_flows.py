"""Albums (tags): creating, assigning, renaming, merging and deleting, end to end.

An album is a tag, so one photo can be in several albums at once; these tests check that
every way of changing tags keeps the albums, the open album and the search consistent.
"""

from __future__ import annotations

import os
import shutil
from datetime import datetime
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication  # noqa: E402

from photolib.core import tagging  # noqa: E402
from photolib.core.config import ImportConfig  # noqa: E402
from photolib.core.db import Library  # noqa: E402
from photolib.core.importer import execute_plan, plan_import, undo_import  # noqa: E402
from photolib.ui.models import LibraryController  # noqa: E402
from tests.fixtures.generate import make_image  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def ctl(qapp, imported: Library) -> LibraryController:
    return LibraryController(imported)


def _albums(ctl: LibraryController, kind: str = "all") -> dict[str, int]:
    return {a.name: a.count for a in tagging.list_albums(ctl.library.conn, kind=None if kind == "all" else kind)}


def _tags_of(ctl: LibraryController, index: int) -> list[str]:
    return ctl.details(index)["tags"]


def test_one_photo_in_several_albums(ctl: LibraryController) -> None:
    ctl.toggleSelected(0)
    ctl.tagSelection(["Aai"], "people")
    ctl.tagSelection(["Goa trip"], "event")
    ctl.addTag(0, "Pune", "place")
    item = ctl.itemIdAt(0)
    for name in ("Aai", "Goa trip", "Pune"):
        ctl.openTag(name)
        assert ctl.indexOfItem(item) >= 0, name
    albums = _albums(ctl)
    assert albums["Aai"] == 1 and albums["Goa trip"] == 1
    assert "Aai" in _albums(ctl, "people") and "Goa trip" in _albums(ctl, "event")


def test_renaming_the_open_album_keeps_it_open(ctl: LibraryController) -> None:
    ctl.openTag("Goa")
    n = ctl.count
    assert n > 0
    tag_id = ctl.library.conn.execute("SELECT id FROM tags WHERE name = 'Goa'").fetchone()[0]
    assert ctl.renameTag(tag_id, "Goa 2019")
    assert ctl.searchTags == ["Goa 2019"] and ctl.count == n


def test_renaming_into_another_album_merges_and_follows(ctl: LibraryController) -> None:
    ctl.openTag("Goa")
    goa = ctl.library.conn.execute("SELECT id FROM tags WHERE name = 'Goa'").fetchone()[0]
    assert ctl.renameTag(goa, "diwali")  # an existing album, other case: merged into it
    assert ctl.searchTags == ["Diwali"] and ctl.count > 0
    assert "Goa" not in _albums(ctl)


def test_deleting_the_open_album_leaves_no_stale_search(ctl: LibraryController) -> None:
    ctl.openTag("Goa")
    goa = ctl.library.conn.execute("SELECT id FROM tags WHERE name = 'Goa'").fetchone()[0]
    ctl.deleteTag(goa)
    assert ctl.searchTags == [] and ctl.count > 0  # back to everything, not an empty grid


def test_add_to_album_lists_albums_not_sources(ctl: LibraryController) -> None:
    names = ctl.albumNames
    assert "Diwali" in names and "WhatsApp" not in names and "Camera" not in names


def test_add_to_album_can_make_a_new_album(ctl: LibraryController) -> None:
    ctl.toggleSelected(0)
    ctl.toggleSelected(1)
    assert ctl.tagSelection(["Birthday 2024"], "event") == ["Birthday 2024"]
    assert _albums(ctl, "event")["Birthday 2024"] == 2


def test_tag_added_by_hand_survives_undo_of_the_import_that_also_added_it(
    imported: Library, cfg: ImportConfig, qapp
) -> None:
    """A duplicate in a later import adds its folder tag to the older photo. If the user then
    tags that photo the same by hand, undoing the later import must keep the user's tag."""
    first = imported.conn.execute("SELECT id, rel_path FROM items WHERE kind = 'photo' ORDER BY id").fetchone()
    dump2 = imported.dump_dir
    (dump2 / "Holi").mkdir(parents=True, exist_ok=True)
    shutil.copy2(imported.root / first[1], dump2 / "Holi" / "copy.jpg")
    execute_plan(plan_import(dump2, imported, cfg), imported, cfg)
    import2 = imported.conn.execute("SELECT MAX(id) FROM imports").fetchone()[0]
    c = LibraryController(imported)
    idx = c.indexOfItem(first[0])
    assert "Holi" in _tags_of(c, idx)
    c.addTag(idx, "Holi", "event")  # the user tags it by hand too
    undo_import(imported, import2)
    c.after_library_change()
    assert "Holi" in _tags_of(c, c.indexOfItem(first[0]))


def test_import_review_kind_applies_to_an_existing_tag(imported: Library, cfg: ImportConfig) -> None:
    # "Goa" exists (kind other) from the first import; a new import says Goa is a Place
    make_image(imported.dump_dir / "Goa" / "IMG_20220101_101010.jpg")
    plan = plan_import(imported.dump_dir, imported, cfg)
    plan.tag_kinds["goa"] = "place"
    execute_plan(plan, imported, cfg)
    kind = imported.conn.execute("SELECT kind FROM tags WHERE name = 'Goa'").fetchone()[0]
    assert kind == "place"


def test_folder_named_like_a_source_does_not_hide_the_source_album(library_root: Path, cfg: ImportConfig) -> None:
    dump = library_root / "Inbox"
    make_image(dump / "WhatsApp" / "IMG-20210304-WA0012.jpg")
    lib = Library.open(library_root)
    execute_plan(plan_import(dump, lib, cfg), lib, cfg)
    kind = lib.conn.execute("SELECT kind FROM tags WHERE name = 'WhatsApp'").fetchone()[0]
    lib.close()
    assert kind == "source"


def test_renaming_a_tag_only_by_case(ctl: LibraryController) -> None:
    goa = ctl.library.conn.execute("SELECT id FROM tags WHERE name = 'Goa'").fetchone()[0]
    assert ctl.renameTag(goa, "GOA")
    assert ctl.library.conn.execute("SELECT name FROM tags WHERE id = ?", (goa,)).fetchone()[0] == "GOA"


def test_removing_the_last_photo_leaves_no_empty_album_behind(ctl: LibraryController) -> None:
    ctl.addTag(0, "Solo")  # a plain ("Other") tag
    ctl.removeTagFromItem(0, "Solo")
    assert "Solo" not in ctl.albumNames and "Solo" not in [r["name"] for r in ctl.tagList._rows]


def test_merge_suggestion_keeps_the_open_album(ctl: LibraryController) -> None:
    ctl.openTag("Diwali pics") if ctl.isTag("Diwali pics") else ctl.openTag("Diwali")
    before = ctl.searchTags[0]
    ctl.mergeTagNames(["Diwali", "Diwali pics"], "Diwali")
    assert ctl.searchTags == ["Diwali"] and ctl.count > 0, before


def test_smart_album_follows_a_renamed_tag(ctl: LibraryController) -> None:
    ctl.openTag("Goa")
    ctl.saveSearch("Goa smart")
    ctl.clearSearch()
    goa = ctl.library.conn.execute("SELECT id FROM tags WHERE name = 'Goa'").fetchone()[0]
    ctl.renameTag(goa, "Goa beach")
    from photolib.core import saved

    (s,) = [s for s in saved.list_all(ctl.library.conn) if s.name == "Goa smart"]
    assert s.filter.tags == ("Goa beach",)


def test_removing_a_tag_from_one_photo_keeps_the_album(ctl: LibraryController) -> None:
    """Removing a tag from one photo never takes it off the others in that album."""
    ctl.openTag("Goa")
    assert ctl.count >= 2
    ids = [ctl.itemIdAt(i) for i in range(ctl.count)]
    ctl.removeTagFromItem(0, "Goa")
    assert ctl.count == len(ids) - 1 and "Goa" in _albums(ctl)


def test_an_empty_person_tag_keeps_its_kind(ctl: LibraryController) -> None:
    """Moving a Person tag from the wrong photo to the right one keeps it a Person."""
    ctl.addTag(0, "Aai", "people")
    ctl.removeTagFromItem(0, "Aai")
    ctl.addTag(1, "Aai")  # tagged again with T / Add tags (kind not chosen)
    assert "Aai" in _albums(ctl, "people")


def test_an_import_never_turns_my_own_tag_into_a_source(imported: Library, cfg: ImportConfig) -> None:
    c = LibraryController(imported)
    c.addTag(0, "WhatsApp gear")  # unrelated
    imported.conn.execute("UPDATE tags SET name = 'Old' WHERE name = 'WhatsApp'")  # no WhatsApp tag yet
    imported.conn.commit()
    c.addTag(0, "WhatsApp")  # the user's own plain tag of that name
    make_image(imported.dump_dir / "Chat" / "IMG-20220304-WA0001.jpg")
    execute_plan(plan_import(imported.dump_dir, imported, cfg), imported, cfg)
    assert imported.conn.execute("SELECT kind FROM tags WHERE name = 'WhatsApp'").fetchone()[0] == "other"
