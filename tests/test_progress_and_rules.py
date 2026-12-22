"""Progress scorecard, folder-name rules, Shift+click ranges and the Go to box."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication  # noqa: E402

from photolib.core import stats, tagging  # noqa: E402
from photolib.core.config import ImportConfig  # noqa: E402
from photolib.core.db import Library  # noqa: E402
from photolib.core.importer import execute_plan, plan_import  # noqa: E402
from photolib.core.review import TagReview, apply_review  # noqa: E402
from photolib.ui.models import LibraryController  # noqa: E402
from tests.fixtures.generate import make_image  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def ctl(qapp, imported: Library) -> LibraryController:
    return LibraryController(imported)


def test_scorecard_counts_add_up(ctl: LibraryController) -> None:
    card = ctl.scorecard()
    assert card["total"] == ctl.count and card["tagged"] + card["untagged"] == card["total"]
    assert sum(y["total"] for y in card["years"]) == card["total"]
    assert sum(y["untagged"] for y in card["years"]) == card["untagged"]
    ctl.addTag(0, "Aai", "people")
    card2 = ctl.scorecard()
    assert card2["people"] >= 1
    (aai,) = [a for a in card2["albums"] if a["name"] == "Aai"]
    assert aai["total"] == 1 and aai["kindLabel"] == "Person"


def test_untagged_by_year_opens_exactly_those_photos(ctl: LibraryController) -> None:
    card = ctl.scorecard()
    year = next(y for y in card["years"] if y["year"] and y["untagged"])
    ctl.openFiltered([], year["year"], True)
    assert ctl.count == year["untagged"]
    source = next(s for s in card["sources"] if s["untagged"])
    ctl.openFiltered([source["source"]], 0, True)
    assert ctl.count == source["untagged"]


def test_album_only_count_means_no_other_tag(imported: Library) -> None:
    conn = imported.conn
    card = stats.scorecard(conn)
    (goa,) = [a for a in card["albums"] if a["name"] == "Goa"]
    ids = [r[0] for r in conn.execute(
        "SELECT it.item_id FROM item_tags it JOIN tags t ON t.id = it.tag_id WHERE t.name = 'Goa'")]
    tagging.add_tags(conn, ids[:1], ["Beach"])
    (goa2,) = [a for a in stats.scorecard(conn)["albums"] if a["name"] == "Goa"]
    assert goa2["only"] == goa["only"] - 1 and goa2["more"] == goa["more"] + 1


def test_renaming_a_tag_makes_a_rule_for_future_imports(imported: Library, cfg: ImportConfig, qapp) -> None:
    c = LibraryController(imported)
    goa = imported.conn.execute("SELECT id FROM tags WHERE name = 'Goa'").fetchone()[0]
    c.renameTag(goa, "Goa trip")
    assert {"name": "Goa", "tag": "Goa trip"} in c.tagRules
    make_image(imported.dump_dir / "Oct 2022 Goa" / "IMG_20221010_101010.jpg")
    execute_plan(plan_import(imported.dump_dir, imported, cfg), imported, cfg)
    tags = [r[0] for r in imported.conn.execute(
        "SELECT t.name FROM items i JOIN item_tags it ON it.item_id = i.id JOIN tags t ON t.id = it.tag_id "
        "WHERE i.original_name = 'IMG_20221010_101010.jpg'")]
    assert "Goa trip" in tags and "Goa" not in tags


def test_review_rename_becomes_a_rule_and_chains_collapse(imported: Library, cfg: ImportConfig) -> None:
    conn = imported.conn
    tagging.add_rule(conn, "Diwali pics", "Diwali")
    tagging.add_rule(conn, "Diwali", "Diwali festival")  # renamed again later
    assert dict(tagging.list_rules(conn)) == {"Diwali pics": "Diwali festival", "Diwali": "Diwali festival"}
    tagging.add_rule(conn, "Diwali festival", "Diwali")  # and back
    assert dict(tagging.list_rules(conn)) == {"Diwali pics": "Diwali", "Diwali festival": "Diwali"}
    make_image(imported.dump_dir / "Diwali pics" / "IMG_20231112_200000.jpg")
    plan = plan_import(imported.dump_dir, imported, cfg)
    rows = apply_review(plan, imported, imported.tag_ignore(), TagReview())
    assert [r.name for r in rows] == ["Diwali"]
    review = TagReview()
    review.rename("Diwali", "Lakshmi Puja")
    assert review.rules() == [("Diwali", "Lakshmi Puja")]


def test_rules_from_the_settings_page(ctl: LibraryController) -> None:
    assert ctl.addTagRule("Pics", "") != "" and ctl.addTagRule("Goa", "goa") != ""
    assert ctl.addTagRule("Old stuff", "Scans") == ""
    assert {"name": "Old stuff", "tag": "Scans"} in ctl.tagRules
    ctl.removeTagRule("Old stuff")
    assert ctl.tagRules == []


def test_shift_click_selects_a_range(ctl: LibraryController) -> None:
    ctl.toggleSelected(2)
    ctl.extendSelection(6)
    assert ctl.selectedCount == 5
    ctl.extendSelection(0)  # from the last clicked (6) back to 0
    assert ctl.selectedCount == 7


def test_filter_state_round_trips_for_back_and_forward(ctl: LibraryController) -> None:
    ctl.openFiltered(["Goa"], 2019, False)
    state, label, n = ctl.filterState(), ctl.filterLabel, ctl.count
    assert "Goa" in label and "2019" in label
    ctl.clearSearch()
    assert ctl.count > n
    ctl.restoreFilter(state)
    assert ctl.count == n and ctl.filterLabel == label


def test_go_to_finds_pages_albums_years_and_months(ctl: LibraryController) -> None:
    def first(q: str) -> tuple[str, str]:
        r = ctl.goToTargets(q)[0]
        return r["kind"], r["key"]

    assert first("prog") == ("section", "progress")
    assert first("goa") == ("album", "Goa")
    assert ("year", "2019") in [(r["kind"], r["key"]) for r in ctl.goToTargets("2019")]
    assert ("month", "2019-10") in [(r["kind"], r["key"]) for r in ctl.goToTargets("oct 2019")]
    assert ("month", "2019-10") in [(r["kind"], r["key"]) for r in ctl.goToTargets("2019-10")]
    assert ctl.goToTargets("")  # pages and actions with nothing typed
    i = ctl.firstIndexOfMonth("2019-10")
    assert i >= 0 and ctl.details(i)["relPath"].startswith("Photos/2019/2019-10")
