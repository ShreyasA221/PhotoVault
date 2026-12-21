"""Read side of the library for the browse UI: queries, month grouping, display text.

Qt-free so it can be tested directly; ``photolib.ui.models`` wraps it.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Collection
from dataclasses import asdict, dataclass, fields, replace
from datetime import date, datetime, timedelta
from pathlib import PurePosixPath

KINDS = ("all", "photo", "video")
SORTS = ("taken_desc", "taken_asc", "added_desc", "name")
SORT_LABELS = {
    "taken_desc": "Newest first",
    "taken_asc": "Oldest first",
    "added_desc": "Recently added",
    "name": "File name",
}
DATE_SOURCE_LABELS = {
    "exif": "Camera metadata",
    "video": "Video metadata",
    "xml": "Camera clip file",
    "filename": "File name",
    "folder": "Folder name",
    "mtime": "File modified time",
    "clock_fixed": "Camera clock, corrected on import",
}
_MONTHS = ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December")


PRINT_FILTERS = ("", "not_printed", "queued", "printed")
PRINT_FILTER_LABELS = {"": "Any", "not_printed": "Not printed yet", "queued": "In print queue", "printed": "Printed"}
SOURCES = ("Camera", "Phone", "WhatsApp", "Screenshot", "")  # "" = source not known
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class BrowseFilter:
    """What the timeline shows. Also the stored form of a saved search (smart album)."""

    kind: str = "all"  # all | photo | video
    hidden_sources: tuple[str, ...] = ()  # e.g. ("WhatsApp",); "" hides files of unknown source
    sort: str = "taken_desc"
    tags: tuple[str, ...] = ()  # all must match (AND), case-insensitive
    text: str = ""  # matches file name, original name and original folder path
    year: int | None = None
    date_from: str | None = None  # YYYY-MM-DD, inclusive
    date_to: str | None = None  # YYYY-MM-DD, inclusive
    untagged: bool = False  # no tags apart from the automatic source tags
    printing: str = ""  # "" | not_printed | queued | printed (print queue, §13)

    @property
    def by_date(self) -> bool:
        return self.sort in ("taken_desc", "taken_asc")

    @property
    def is_search(self) -> bool:
        """True when anything narrows the results (the sort order doesn't)."""
        return replace(self, sort="taken_desc") != BrowseFilter()

    def with_(self, **changes) -> BrowseFilter:
        return replace(self, **changes)

    def describe(self) -> str:
        parts = []
        if self.tags:
            parts.append(" + ".join(self.tags))
        if self.text:
            parts.append(f"“{self.text}”")
        if self.year:
            parts.append(str(self.year))
        if self.date_from or self.date_to:
            parts.append(f"{self.date_from or '…'} to {self.date_to or '…'}")
        if self.kind != "all":
            parts.append("videos" if self.kind == "video" else "photos")
        if self.untagged:
            parts.append("untagged")
        if self.printing:
            parts.append({"not_printed": "not printed yet", "queued": "in print queue",
                          "printed": "printed"}[self.printing])
        if self.hidden_sources:
            parts.append("hiding " + ", ".join(s or "unknown source" for s in self.hidden_sources))
        return " · ".join(parts)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> BrowseFilter:
        """Parse a stored filter; anything invalid falls back to the default."""
        try:
            raw = json.loads(text)
            known = {f.name for f in fields(cls)}
            data = {k: v for k, v in raw.items() if k in known}
            for key in ("tags", "hidden_sources"):
                if key in data:
                    data[key] = tuple(str(v) for v in data[key])
            f = cls(**data)
            f.validate()
            return f
        except (ValueError, TypeError, AttributeError):
            return cls()

    def validate(self) -> None:
        if self.kind not in KINDS or self.sort not in SORTS:
            raise ValueError("bad kind or sort")
        if self.printing not in PRINT_FILTERS:
            raise ValueError("bad print filter")
        for d in (self.date_from, self.date_to):
            if d is not None and not _DATE_RE.match(d):
                raise ValueError(f"bad date {d!r}")
        if self.year is not None and not 1900 <= int(self.year) <= 2200:
            raise ValueError("bad year")


@dataclass(frozen=True)
class GridItem:
    id: int
    rel_path: str
    kind: str
    taken_at: str | None
    sha1: str
    duration: float | None
    has_raw: bool
    source: str | None
    print_state: str = ""  # "" | queued (queued or exported) | printed

    @property
    def month(self) -> str | None:
        return self.taken_at[:7] if self.taken_at else None


@dataclass(frozen=True)
class GridRow:
    kind: str  # header | tiles
    title: str = ""
    meta: str = ""
    year: int | None = None
    start: int = 0  # index into the item list
    count: int = 0
    key: str = ""  # header rows: the month ("2019-10", "" = Undated)
    collapsed: bool = False  # header rows: its tiles are hidden


_VISIBLE = "i.deleted_at IS NULL AND i.id NOT IN (SELECT paired_raw_id FROM items WHERE paired_raw_id IS NOT NULL)"


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _next_day(d: str) -> str:
    return (date.fromisoformat(d) + timedelta(days=1)).isoformat()


def _where(f: BrowseFilter) -> tuple[str, list]:
    clauses, args = [_VISIBLE], []
    if f.kind == "photo":
        clauses.append("i.kind IN ('photo', 'raw')")
    elif f.kind == "video":
        clauses.append("i.kind = 'video'")
    if f.hidden_sources:
        clauses.append(f"COALESCE(i.source, '') NOT IN ({','.join('?' * len(f.hidden_sources))})")
        args += list(f.hidden_sources)
    for tag in f.tags:
        clauses.append(
            "EXISTS (SELECT 1 FROM item_tags it JOIN tags t ON t.id = it.tag_id "
            "WHERE it.item_id = i.id AND t.name = ?)"  # tags.name is COLLATE NOCASE
        )
        args.append(tag)
    if f.text.strip():
        like = _like(f.text.strip())
        clauses.append(
            "(i.filename LIKE ? ESCAPE '\\' OR i.original_name LIKE ? ESCAPE '\\' "
            "OR i.original_relpath LIKE ? ESCAPE '\\')"
        )
        args += [like, like, like]
    if f.year:
        clauses.append("i.taken_at >= ? AND i.taken_at < ?")
        args += [f"{int(f.year):04d}-01-01", f"{int(f.year) + 1:04d}-01-01"]
    if f.date_from:
        clauses.append("i.taken_at >= ?")
        args.append(f.date_from)
    if f.date_to:
        clauses.append("i.taken_at < ?")
        args.append(_next_day(f.date_to))
    if f.untagged:
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM item_tags it JOIN tags t ON t.id = it.tag_id "
            "WHERE it.item_id = i.id AND t.kind <> 'source')"
        )
    if f.printing == "printed":
        clauses.append("EXISTS (SELECT 1 FROM print_items p WHERE p.item_id = i.id AND p.status = 'printed')")
    elif f.printing == "queued":
        clauses.append("EXISTS (SELECT 1 FROM print_items p WHERE p.item_id = i.id AND p.status <> 'printed')")
    elif f.printing == "not_printed":
        clauses.append("i.kind <> 'video' AND NOT EXISTS "
                       "(SELECT 1 FROM print_items p WHERE p.item_id = i.id AND p.status = 'printed')")
    return " AND ".join(clauses), args


_PRINT_STATE = (
    "(SELECT CASE WHEN SUM(p.status <> 'printed') > 0 THEN 'queued' WHEN COUNT(*) > 0 THEN 'printed' "
    "ELSE '' END FROM print_items p WHERE p.item_id = i.id)"
)


def query_items(conn: sqlite3.Connection, f: BrowseFilter) -> list[GridItem]:
    where, args = _where(f)
    order = {
        "taken_desc": "i.taken_at IS NULL, i.taken_at DESC, i.rel_path DESC",
        "taken_asc": "i.taken_at IS NULL, i.taken_at ASC, i.rel_path ASC",
        "added_desc": "i.added_at DESC, i.id DESC",
        "name": "i.filename COLLATE NOCASE, i.id",
    }[f.sort]
    rows = conn.execute(
        f"SELECT i.id, i.rel_path, i.kind, i.taken_at, i.sha1, i.duration, "
        f"i.paired_raw_id IS NOT NULL, i.source, {_PRINT_STATE} FROM items i WHERE {where} ORDER BY {order}",
        args,
    )
    return [GridItem(r[0], r[1], r[2], r[3], r[4], r[5], bool(r[6]), r[7], r[8] or "") for r in rows]


def month_tags(conn: sqlite3.Connection, f: BrowseFilter | None = None, top: int = 2) -> dict[str, list[str]]:
    """The most used tags per month ('2019-10' -> ['Diwali', 'Pune']), source tags left out."""
    where, args = _where(f or BrowseFilter())
    rows = conn.execute(
        f"""SELECT substr(i.taken_at, 1, 7) AS m, t.name, COUNT(*) AS n
            FROM items i JOIN item_tags it ON it.item_id = i.id JOIN tags t ON t.id = it.tag_id
            WHERE {where} AND i.taken_at IS NOT NULL AND t.kind <> 'source'
            GROUP BY m, t.id ORDER BY m, n DESC, t.name COLLATE NOCASE""",
        args,
    )
    out: dict[str, list[str]] = {}
    for month, name, _n in rows:
        tags = out.setdefault(month, [])
        if len(tags) < top:
            tags.append(name)
    return out


def _month_title(month: str | None) -> str:
    if not month:
        return "Undated"
    return f"{_MONTHS[int(month[5:7]) - 1]} {month[:4]}"


def build_rows(
    items: list[GridItem],
    columns: int,
    *,
    by_date: bool = True,
    month_tags: dict[str, list[str]] | None = None,
    collapsed: Collection[str] = (),
) -> list[GridRow]:
    """Flatten items into header rows and rows of up to ``columns`` tiles. Months in
    ``collapsed`` keep their header but show no tiles."""
    columns = max(1, columns)
    rows: list[GridRow] = []

    def tile_rows(start: int, end: int, year: int | None) -> None:
        for s in range(start, end, columns):
            rows.append(GridRow("tiles", year=year, start=s, count=min(columns, end - s)))

    if not by_date:
        tile_rows(0, len(items), None)
        return rows

    start = 0
    while start < len(items):
        month = items[start].month
        end = start
        while end < len(items) and items[end].month == month:
            end += 1
        year = int(month[:4]) if month else None
        n = end - start
        tags = (month_tags or {}).get(month or "", [])
        meta = " · ".join([*tags, f"{n} item" + ("" if n == 1 else "s")])
        key = month or ""
        folded = key in collapsed
        rows.append(GridRow("header", title=_month_title(month), meta=meta, year=year, start=start, count=n,
                            key=key, collapsed=folded))
        if not folded:
            tile_rows(start, end, year)
        start = end
    return rows


def year_index(rows: list[GridRow]) -> list[tuple[int | None, int]]:
    """(year, first row index) in display order; None = Undated."""
    out: list[tuple[int | None, int]] = []
    seen: set[int | None] = set()
    for idx, r in enumerate(rows):
        if r.kind == "header" and r.year not in seen:
            seen.add(r.year)
            out.append((r.year, idx))
    return out


# ------------------------------------------------------------------ display text


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return ""
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def format_size(n: int | None) -> str:
    if n is None:
        return ""
    size = float(n)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit in ("bytes", "KB", "MB") else f"{size:.1f} {unit}"
        size /= 1024
    return ""  # pragma: no cover


def format_taken(taken_at: str | None, source: str | None = None, *, seconds: bool = True) -> str:
    if not taken_at:
        return "Unknown"
    dt = datetime.fromisoformat(taken_at)
    day = f"{dt.day} {_MONTHS[dt.month - 1][:3]} {dt.year}"
    if source in ("filename", "folder") and dt.time() == datetime.min.time():
        return day  # only the day is known
    hour = dt.hour % 12 or 12
    ampm = "am" if dt.hour < 12 else "pm"
    clock = f"{hour}:{dt.minute:02d}:{dt.second:02d}" if seconds else f"{hour}:{dt.minute:02d}"
    return f"{day}, {clock} {ampm}"


def item_details(conn: sqlite3.Connection, item_id: int) -> dict:
    """Everything the viewer's info panel shows for one item."""
    r = conn.execute(
        """SELECT i.id, i.rel_path, i.filename, i.original_name, i.original_relpath, i.kind, i.taken_at,
                  i.date_source, i.date_confidence, i.size, i.width, i.height, i.duration, i.camera,
                  raw.original_name, raw.rel_path
           FROM items i LEFT JOIN items raw ON raw.id = i.paired_raw_id WHERE i.id = ?""",
        (item_id,),
    ).fetchone()
    if not r:
        return {}
    (iid, rel_path, filename, original_name, original_relpath, kind, taken_at, date_source,
     confidence, size, width, height, duration, camera, raw_name, raw_rel) = r

    tags = [t[0] for t in conn.execute(
        "SELECT t.name FROM tags t JOIN item_tags it ON it.tag_id = t.id WHERE it.item_id = ? "
        "ORDER BY t.name COLLATE NOCASE", (iid,))]
    folder_parts = PurePosixPath(original_relpath).parent.parts

    details = [{"label": "Taken", "value": format_taken(taken_at, date_source)}]
    date_from = DATE_SOURCE_LABELS.get(date_source or "", "Not known")
    if confidence == "low":
        date_from += " (low confidence)"
    details.append({"label": "Date from", "value": date_from})
    if camera:
        details.append({"label": "Camera", "value": camera})
    dims = f"{width}×{height}" if width and height else ""
    if kind == "video":
        length = " · ".join(p for p in (format_duration(duration), dims) if p)
        if length:
            details.append({"label": "Length", "value": length})
    elif dims:
        details.append({"label": "Dimensions", "value": dims})
    details.append({"label": "Size", "value": format_size(size)})
    details.append({"label": "Original", "value": original_name + (f" + {raw_name}" if raw_name else "")})

    stored = [{"name": "This laptop", "status": "Original", "ok": True}]
    for label, verified_at, copied_at in conn.execute(
        """SELECT bt.label, bf.verified_at, bf.copied_at FROM backup_targets bt
           LEFT JOIN backup_files bf ON bf.target_id = bt.id AND bf.item_id = ? ORDER BY bt.label""",
        (iid,),
    ):
        status = "Verified" if verified_at else "Copied, not verified" if copied_at else "Not backed up yet"
        stored.append({"name": label, "status": status, "ok": bool(verified_at)})

    return {
        "id": iid,
        "relPath": rel_path,
        "rawRelPath": raw_rel,
        "filename": filename,
        "kind": kind,
        "takenShort": format_taken(taken_at, date_source, seconds=False),
        "tags": tags,
        "fromFolder": " \\ ".join(folder_parts),
        "details": details,
        "storedOn": stored,
    }
