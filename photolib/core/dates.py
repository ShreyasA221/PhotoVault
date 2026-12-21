"""Find when a photo was taken (CLAUDE.md §5 step 2), best source first."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from photolib.core.metadata import Meta

MIN_YEAR = 1990  # earlier dates are almost always a reset camera clock or FAT's 1980 default

_DATE_TIME_RE = re.compile(
    r"""
    (?<!\d)
    (?P<y>(?:19|20)\d{2}) (?P<sep>[-_.]?) (?P<mo>\d{2}) (?P=sep) (?P<d>\d{2})
    (?:
        (?:[-_ T.]|\ at\ )?
        (?P<h>\d{2}) [-_.:]? (?P<mi>\d{2}) [-_.:]? (?P<s>\d{2})
        (?:[-_.]?\d{3})?            # milliseconds (Pixel, Android screenshots)
    )?
    (?!\d)
    """,
    re.VERBOSE,
)

_WHATSAPP_RE = re.compile(r"^(?:IMG|VID|AUD|PTT|STK|DOC)-(\d{8})-WA(\d+)", re.IGNORECASE)

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_MONTH_ALT = "|".join(sorted(_MONTHS, key=len, reverse=True))
_MONTH_YEAR_RE = re.compile(
    rf"(?<![^\W\d_])(?P<m>{_MONTH_ALT})(?![^\W\d_])[\s\-_.,']*(?P<y>(?:19|20)\d{{2}})(?!\d)"
    rf"|(?<!\d)(?P<y2>(?:19|20)\d{{2}})[\s\-_.,']*(?P<m2>{_MONTH_ALT})(?![^\W\d_])",
    re.IGNORECASE,
)
_YEAR_MONTH_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})[-_.](\d{2})(?![-_.]?\d)")
_YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")


@dataclass(frozen=True)
class DateResult:
    taken_at: datetime | None = None
    source: str | None = None  # exif | video | xml | filename | folder | mtime
    confidence: str | None = None  # high | medium | low


def _valid(y: int, mo: int, d: int, h: int = 0, mi: int = 0, s: int = 0) -> datetime | None:
    try:
        return datetime(y, mo, d, h, mi, s)
    except ValueError:
        return None


def parse_exif_datetime(value: str | None) -> datetime | None:
    """Parse ``YYYY:MM:DD HH:MM:SS`` (optionally with sub-seconds / offset)."""
    if not value:
        return None
    m = re.match(r"\s*(\d{4})[:\-](\d{2})[:\-](\d{2})[ T](\d{2}):(\d{2}):(\d{2})", value)
    if not m:
        return None
    return _valid(*(int(g) for g in m.groups()))


def date_from_filename(name: str) -> tuple[datetime, bool] | None:
    """Date in a file name. Returns (datetime, has_time) or None."""
    if wa := _WHATSAPP_RE.match(name):
        s = wa.group(1)
        dt = _valid(int(s[:4]), int(s[4:6]), int(s[6:8]))
        return (dt, False) if dt else None
    for m in _DATE_TIME_RE.finditer(name):
        y, mo, d = int(m["y"]), int(m["mo"]), int(m["d"])
        if m["h"] is not None:
            dt = _valid(y, mo, d, int(m["h"]), int(m["mi"]), int(m["s"]))
            if dt:
                return dt, True
        dt = _valid(y, mo, d)
        if dt:
            return dt, False
    return None


def _date_in_folder(name: str) -> tuple[datetime, str] | None:
    for m in _DATE_TIME_RE.finditer(name):
        dt = _valid(int(m["y"]), int(m["mo"]), int(m["d"]))
        if dt and m["sep"]:  # require separators: "20191027" in a folder is too ambiguous
            return dt, "day"
    if m := _MONTH_YEAR_RE.search(name):
        month = _MONTHS[(m["m"] or m["m2"]).lower()]
        return datetime(int(m["y"] or m["y2"]), month, 1), "month"
    if m := _YEAR_MONTH_RE.search(name):
        dt = _valid(int(m[1]), int(m[2]), 1)
        if dt:
            return dt, "month"
    if m := _YEAR_RE.search(name):
        return datetime(int(m[1]), 1, 1), "year"
    return None


def date_from_folders(parts: Sequence[str]) -> tuple[datetime, str] | None:
    """Date in folder names, deepest folder first. Returns (datetime, precision)."""
    for part in reversed(parts):
        if found := _date_in_folder(part):
            return found
    return None


def _plausible(dt: datetime | None, now: datetime) -> bool:
    return dt is not None and MIN_YEAR <= dt.year and dt <= now.replace(year=now.year + 1)


def resolve_date(
    meta: Meta,
    filename: str,
    folder_parts: Sequence[str],
    mtime: float,
    *,
    now: datetime | None = None,
) -> DateResult:
    now = now or datetime.now()
    if _plausible(meta.taken_at, now):
        return DateResult(meta.taken_at, meta.taken_source, "high")
    if (found := date_from_filename(filename)) and _plausible(found[0], now):
        dt, has_time = found
        return DateResult(dt, "filename", "high" if has_time else "medium")
    if (found := date_from_folders(folder_parts)) and _plausible(found[0], now):
        dt, precision = found
        return DateResult(dt, "folder", "low" if precision == "year" else "medium")
    try:
        modified = datetime.fromtimestamp(mtime).replace(microsecond=0)
    except (OverflowError, OSError, ValueError):
        modified = None
    if _plausible(modified, now):
        return DateResult(modified, "mtime", "low")
    return DateResult()
