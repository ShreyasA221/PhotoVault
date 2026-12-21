"""Milestone 5: the import review (tag choices, ignore list, camera clock) before moving."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from photolib.core import review
from photolib.core.config import ImportConfig
from photolib.core.db import Library
from photolib.core.importer import execute_plan, plan_import
from photolib.core.review import Shift, TagReview
from tests.conftest import SONY
from tests.fixtures.generate import make_image


@pytest.fixture
def lib(library_root: Path):
    lib = Library.open(library_root)
    yield lib
    lib.close()


def _tags(plan) -> dict[str, list[str]]:
    return {i.file.relpath.as_posix(): list(i.tags) for i in plan.items}


def test_review_tags_list_counts_kinds_and_folders(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    plan = plan_import(sample_dump, lib, cfg)
    rows = {t.name: t for t in review.apply_review(plan, lib, lib.tag_ignore(), TagReview())}
    assert rows["Pune"].count == 3 and rows["Pune"].on and rows["Pune"].kind == "other"
    assert rows["Pune"].folders == ["Family \\ 2019 Diwali \\ Pune"]
    assert rows["Diwali"].count == 3
    # the duplicate's folder tags are listed too (they go onto the kept copy)
    assert "Diwali pics" in rows


def test_rename_merge_exclude_and_kind(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    plan = plan_import(sample_dump, lib, cfg)
    choices = TagReview()
    choices.rename("Diwali pics", "Diwali")  # merge
    choices.rename("Goa", "Goa trip")
    choices.set_on("Family", False)
    choices.set_kind("Pune", "place")
    rows = {t.name: t for t in review.apply_review(plan, lib, lib.tag_ignore(), choices)}
    assert "Diwali pics" not in rows and "Goa" not in rows
    assert rows["Goa trip"].count == 2
    assert rows["Family"].on is False  # still listed so it can be ticked again
    assert rows["Pune"].kind == "place"
    tags = _tags(plan)
    # the kept copy also carries its duplicate's folder tags ("Backup"; "Diwali pics" merged away)
    assert tags["Family/2019 Diwali/Pune/DSC01234.JPG"] == ["Diwali", "Pune", "Backup"]
    assert "Goa trip" in tags["Oct 2019 Goa/beach.jpg"]
    assert "Family" not in plan.tag_counts and "Goa trip" in plan.tag_counts
    # applying again from scratch gives the same result
    review.apply_review(plan, lib, lib.tag_ignore(), choices)
    assert _tags(plan) == tags
    # the choices reach the database
    execute_plan(plan, lib, cfg)
    kinds = dict(lib.conn.execute("SELECT name, kind FROM tags"))
    assert kinds["Pune"] == "place" and "Family" not in kinds and "Diwali pics" not in kinds
    assert "Goa trip" in kinds


def test_ignore_list_change_retags_without_rescanning(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    plan = plan_import(sample_dump, lib, cfg)
    rows = {t.name for t in review.apply_review(plan, lib, [*lib.tag_ignore(), "Family", "Old stuff"], TagReview())}
    assert "Family" not in rows and "Old stuff" not in rows and "Pune" in rows
    assert _tags(plan)["Family/2019 Diwali/Pune/DSC01234.JPG"] == ["Diwali", "Pune", "Backup", "Diwali pics"]


def _goa_dump(dump: Path) -> None:
    """A trip where the a6100 clock was a year behind the phone."""
    folder = dump / "2018 Goa"
    for n, minute in enumerate((0, 20, 40)):
        make_image(folder / f"DSC0{1000 + n}.JPG", datetime(2017, 12, 20, 10, minute), **SONY)
        make_image(folder / f"IMG_20181220_10{minute + 5:02d}00.jpg")
    make_image(dump / "Home/DSC02000.JPG", datetime(2019, 1, 1, 9, 0), **SONY)


def test_camera_clock_offset_is_suggested_and_applied(dump: Path, lib: Library, cfg: ImportConfig) -> None:
    _goa_dump(dump)
    plan = plan_import(dump, lib, cfg)
    (s,) = review.clock_suggestions(plan)
    assert s.folder == "2018 Goa" and s.shift == Shift(years=1)
    assert s.shift.label == "+1 year" and s.camera_count == 3 and s.phone_count == 3
    assert "a year" in s.text or "1 year" in s.text
    choices = TagReview()
    choices.shifts["2018 Goa"] = s.shift
    review.apply_review(plan, lib, lib.tag_ignore(), choices)
    shifted = [i for i in plan.items if i.file.path.name.startswith("DSC0100")]
    assert all(i.date.taken_at.year == 2018 and i.date.source == "clock_fixed" for i in shifted)
    assert sorted(i.target_rel for i in shifted)[0] == "Library/2018/2018-12/20181220_100000.jpg"
    # other folders untouched
    home = next(i for i in plan.items if i.file.path.name == "DSC02000.JPG")
    assert home.date.taken_at == datetime(2019, 1, 1, 9, 0)
    # once applied the suggestion goes away; undoing the choice restores the camera dates
    assert review.clock_suggestions(plan) == []
    choices.shifts.clear()
    review.apply_review(plan, lib, lib.tag_ignore(), choices)
    assert all(i.date.taken_at.year == 2017 and i.date.source == "exif" for i in shifted)


def test_time_zone_offset_rounds_to_quarter_hours(dump: Path, lib: Library, cfg: ImportConfig) -> None:
    folder = dump / "Wedding"
    for n in range(3):
        # camera left on UTC: 5 h 30 min behind the phone
        make_image(folder / f"DSC0{3000 + n}.JPG", datetime(2021, 2, 14, 12, n * 10, 7), **SONY)
        make_image(folder / f"IMG_20210214_17{35 + n * 10:02d}00.jpg")
    plan = plan_import(dump, lib, cfg)
    (s,) = review.clock_suggestions(plan)
    assert s.shift == Shift(seconds=int(timedelta(hours=5, minutes=30).total_seconds()))
    assert s.shift.label == "+5 h 30 min"


def test_no_suggestion_when_clocks_agree(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    assert review.clock_suggestions(plan_import(sample_dump, lib, cfg)) == []


def test_shift_labels() -> None:
    assert Shift(years=-2).label == "-2 years"
    assert Shift(seconds=-3600).label == "-1 h"
    assert Shift(seconds=3 * 86400 + 900).label == "+3 days 15 min"
    assert Shift(years=1).apply(datetime(2020, 2, 29, 10)) == datetime(2021, 2, 28, 10)


def test_summary_numbers(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    plan = plan_import(sample_dump, lib, cfg)
    s = review.summary(plan)
    assert s["found"] == 16  # 14 to import + 1 duplicate + 1 unsupported
    assert s["toMove"] == 14 and s["duplicates"] == 1 and s["undated"] == 1 and s["lowConfidence"] == 1
    assert s["months"] == 6 and s["unsupported"] == 1
