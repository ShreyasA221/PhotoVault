"""Tags from folder names, source tags, and merge suggestions (CLAUDE.md §5 step 5)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence

from photolib.core.config import STRUCTURAL_DIRS
from photolib.core.dates import _MONTH_ALT

# Camera DCF folders: 100MSDCF, 101CANON, 100APPLE, 100_PANA ...
_DCF_RE = re.compile(r"^\d{3}[A-Z0-9_]{5}$", re.IGNORECASE)
_DATE_BITS_RE = re.compile(
    r"(?<!\d)(?:19|20)\d{2}(?:[-_.]\d{1,2}(?:[-_.]\d{1,2})?)?(?!\d)"  # 2019, 2019-10, 2019-10-27
    r"|(?<!\d)\d{1,2}[-_.]\d{1,2}[-_.](?:19|20)\d{2}(?!\d)"  # 27.10.2019
    rf"|(?<![^\W\d_])(?:{_MONTH_ALT})(?![^\W\d_])",
    re.IGNORECASE,
)
_SEPARATORS_RE = re.compile(r"[\s_\-.,()\[\]']+")
_FILLER_WORDS = frozenset(
    {"pics", "pic", "photos", "photo", "pictures", "images", "pix", "videos", "vids", "album"}
)

_PHONE_MAKES = (
    "apple", "google", "samsung", "oneplus", "xiaomi", "redmi", "oppo", "vivo",
    "realme", "motorola", "huawei", "honor", "nokia", "hmd", "lg", "asus", "nothing",
)
_CAMERA_MAKES = (
    "sony", "canon", "nikon", "fujifilm", "olympus", "om digital", "panasonic",
    "pentax", "ricoh", "leica", "gopro", "dji",
)


def clean_folder_name(name: str) -> str:
    """Strip years, dates and month names; tidy separators."""
    stripped = _DATE_BITS_RE.sub(" ", name)
    return _SEPARATORS_RE.sub(" ", stripped).strip()


def _is_structural(name: str) -> bool:
    return name.casefold() in STRUCTURAL_DIRS or bool(_DCF_RE.match(name))


def folder_tags(parts: Sequence[str], ignore: Iterable[str], rules: Mapping[str, str] | None = None) -> list[str]:
    """Tags for a file from the folder names on its relative path. ``rules`` (casefolded name ->
    tag) are the user's folder-name rules: "Diwali pics" -> "Diwali"."""
    ignored = {i.casefold() for i in ignore}
    rules = rules or {}
    tags: list[str] = []
    seen: set[str] = set()
    for part in parts:
        if part.casefold() in ignored or _is_structural(part):
            continue
        tag = clean_folder_name(part)
        tag = rules.get(tag.casefold(), rules.get(part.casefold(), tag))
        key = tag.casefold()
        if not tag or tag.isdigit() or key in ignored or key in seen:
            continue
        seen.add(key)
        tags.append(tag)
    return tags


def merge_key(name: str) -> str:
    words = clean_folder_name(name).casefold().split()
    kept = [w for w in words if w not in _FILLER_WORDS]
    return " ".join(kept or words)


def suggest_merges(names: Iterable[str]) -> list[list[str]]:
    """Groups of tag names that are probably the same tag, in first-seen order."""
    groups: dict[str, list[str]] = {}
    for name in names:
        group = groups.setdefault(merge_key(name), [])
        if name.casefold() not in {n.casefold() for n in group}:
            group.append(name)
    return [g for g in groups.values() if len(g) > 1]


def source_tag(filename: str, make: str | None = None) -> str | None:
    """WhatsApp | Screenshot | Camera | Phone, or None."""
    name = filename.casefold()
    if re.match(r"(img|vid|aud|ptt|stk)-\d{8}-wa\d+", name) or name.startswith("whatsapp "):
        return "WhatsApp"
    if name.startswith("screenshot"):
        return "Screenshot"
    if re.match(r"(_?dsc_?\d{4,5}|c\d{4})\.", name):
        return "Camera"
    if re.match(r"(img|vid)_\d{8}_\d{6}|pxl_\d{8}_|signal-", name):
        return "Phone"
    if make:
        m = make.casefold()
        if m.startswith(_PHONE_MAKES):
            return "Phone"
        if m.startswith(_CAMERA_MAKES):
            return "Camera"
    return None
