from __future__ import annotations

import pytest

from photolib.core.config import DEFAULT_TAG_IGNORE
from photolib.core.tags import folder_tags, merge_key, source_tag, suggest_merges


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        (["Family", "2019 Diwali", "Pune"], ["Family", "Diwali", "Pune"]),
        (["Oct 2019 Goa"], ["Goa"]),
        (["2019-10-27 Diwali"], ["Diwali"]),
        (["DCIM", "100MSDCF"], []),
        (["Card2", "DCIM", "100MSDCF"], ["Card2"]),
        (["PRIVATE", "M4ROOT", "CLIP"], []),
        (["WhatsApp Images"], []),
        (["New folder", "2019"], []),
        (["2019 Photos"], []),  # "Photos" after stripping the year is ignored
        (["Family", "family"], ["Family"]),  # no case-only repeats
        (["कुटुंब", "दिवाळी 2020"], ["कुटुंब", "दिवाळी"]),
        (["  Goa  trip_ "], ["Goa trip"]),
    ],
)
def test_folder_tags(parts: list[str], expected: list[str]) -> None:
    assert folder_tags(parts, DEFAULT_TAG_IGNORE) == expected


def test_ignore_list_is_case_insensitive_and_editable() -> None:
    assert folder_tags(["camera", "Goa"], DEFAULT_TAG_IGNORE) == ["Goa"]
    assert folder_tags(["Family", "Goa"], ["family"]) == ["Goa"]


def test_merge_key() -> None:
    assert merge_key("diwali 2019") == merge_key("Diwali") == merge_key("DIWALI pics")
    assert merge_key("Goa trip") != merge_key("Goa")


def test_suggest_merges() -> None:
    names = ["Diwali", "DIWALI pics", "Diwali photos", "Goa", "Pune"]
    assert suggest_merges(names) == [["Diwali", "DIWALI pics", "Diwali photos"]]


@pytest.mark.parametrize(
    ("name", "make", "expected"),
    [
        ("IMG-20210304-WA0012.jpg", None, "WhatsApp"),
        ("WhatsApp Image 2021-03-04 at 18.32.05.jpeg", None, "WhatsApp"),
        ("Screenshot_20200101-101010.png", None, "Screenshot"),
        ("DSC01234.JPG", None, "Camera"),
        ("C0001.MP4", None, "Camera"),
        ("IMG_20191027_183205.jpg", None, "Phone"),
        ("PXL_20191027_183205123.jpg", None, "Phone"),
        ("IMG_1234.HEIC", "Apple", "Phone"),
        ("anything.jpg", "SONY", "Camera"),
        ("anything.jpg", None, None),
    ],
)
def test_source_tag(name: str, make: str | None, expected: str | None) -> None:
    assert source_tag(name, make) == expected
