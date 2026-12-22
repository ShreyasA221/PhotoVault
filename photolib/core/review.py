"""The import review (CLAUDE.md §5.5-5.7): what the user decides between the dry run and the move.

``apply_review`` rebuilds a plan's tags and dates from scratch every time, from the scanned
files plus the user's choices, so choices can be changed and undone freely before moving.
Nothing here touches the disk or the database.
"""

from __future__ import annotations

import calendar
import statistics
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from photolib.core.db import Library
from photolib.core.dates import DateResult
from photolib.core.importer import ImportPlan, PlannedItem, count_tags, finish_names
from photolib.core.tags import folder_tags

_CAMERA_DATE_SOURCES = ("exif", "xml", "video")
_PHONE_DATE_SOURCES = ("exif", "video", "filename")
_MIN_GROUP = 2           # photos of each kind needed in a folder to compare clocks
_MIN_OFFSET_S = 3600     # smaller differences are just the time between shots
_QUARTER_HOUR = 900
_YEAR_DAYS = 300         # differences this big are a wrong year, not a time zone


# ====================================================================== shifts


@dataclass(frozen=True)
class Shift:
    """A camera-clock correction: whole years (calendar), or seconds."""

    years: int = 0
    seconds: int = 0

    def apply(self, dt: datetime) -> datetime:
        if self.years:
            year = dt.year + self.years
            day = min(dt.day, calendar.monthrange(year, dt.month)[1])  # 29 Feb -> 28 Feb
            dt = dt.replace(year=year, day=day)
        return dt + timedelta(seconds=self.seconds)

    @property
    def label(self) -> str:
        if self.years:
            n = abs(self.years)
            return f"{'+' if self.years > 0 else '-'}{n} year{'s' if n != 1 else ''}"
        sign = "+" if self.seconds >= 0 else "-"
        return sign + _duration(abs(self.seconds))

    def to_json(self) -> dict:
        return {"years": self.years, "seconds": self.seconds}


def _duration(total: int) -> str:
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    parts = []
    if days:
        parts.append(f"{days} day{'s' if days != 1 else ''}")
    if hours:
        parts.append(f"{hours} h")
    if minutes:
        parts.append(f"{minutes} min")
    return " ".join(parts) or "0 min"


@dataclass(frozen=True)
class ClockSuggestion:
    folder: str          # dump-relative folder, '/'-separated
    shift: Shift
    camera: str
    camera_count: int
    phone_count: int

    @property
    def text(self) -> str:
        early = (self.shift.years or self.shift.seconds) > 0
        amount = self.shift.label[1:]
        amount = "a year" if amount == "1 year" else amount
        return (f"{self.camera} photos in {self.folder.replace('/', ' \\ ')} look {amount} "
                f"{'early' if early else 'late'} compared with phone photos from the same folder.")


def _folder_key(item: PlannedItem) -> str:
    return item.file.relpath.parent.as_posix()


def _stamp(dt: datetime) -> float:
    return (dt - datetime(1970, 1, 1)).total_seconds()


def clock_suggestions(plan: ImportPlan) -> list[ClockSuggestion]:
    """Folders where camera and phone times disagree (camera clock wrong). Ignores folders already shifted."""
    shifted = {_folder_key(i).casefold() for i in plan.items if i.original_date is not None}
    groups: dict[str, tuple[list[PlannedItem], list[PlannedItem]]] = {}
    for item in plan.items:
        d = item.date
        if item.is_paired_raw or d.taken_at is None or _folder_key(item).casefold() in shifted:
            continue
        cam, phone = groups.setdefault(_folder_key(item).casefold(), ([], []))
        if item.source == "Camera" and d.source in _CAMERA_DATE_SOURCES:
            cam.append(item)
        elif item.source == "Phone" and d.source in _PHONE_DATE_SOURCES:
            phone.append(item)

    out = []
    for cam, phone in groups.values():
        if len(cam) < _MIN_GROUP or len(phone) < _MIN_GROUP:
            continue
        delta = statistics.median(_stamp(i.date.taken_at) for i in phone) - statistics.median(
            _stamp(i.date.taken_at) for i in cam)
        if abs(delta) >= _YEAR_DAYS * 86400:
            shift = Shift(years=round(delta / (365.25 * 86400)))
        else:
            q = round(delta / _QUARTER_HOUR) * _QUARTER_HOUR
            if abs(q) < _MIN_OFFSET_S:
                continue
            shift = Shift(seconds=int(q))
        cameras = Counter(i.meta.camera for i in cam if i.meta.camera)
        out.append(ClockSuggestion(
            folder=_folder_key(cam[0]),
            shift=shift,
            camera=cameras.most_common(1)[0][0] if cameras else "Camera",
            camera_count=len(cam),
            phone_count=len(phone),
        ))
    return sorted(out, key=lambda s: s.folder.casefold())


# ====================================================================== tag choices


@dataclass
class TagReview:
    """The user's choices; every key is a casefolded tag name."""

    renames: dict[str, str] = field(default_factory=dict)     # folder tag -> new name
    excluded: set[str] = field(default_factory=set)           # names not applied
    kinds: dict[str, str] = field(default_factory=dict)       # kind for a new tag
    shifts: dict[str, Shift] = field(default_factory=dict)    # dump folder -> clock shift
    labels: dict[str, str] = field(default_factory=dict)      # renamed folder tag as first shown

    def rename(self, old: str, new: str) -> None:
        new = new.strip()
        if not new or new == old:
            return
        old_cf = old.casefold()
        self.labels.setdefault(old_cf, old)
        for k, v in list(self.renames.items()):
            if v.casefold() == old_cf:
                self.renames[k] = new
        if old_cf not in self.renames:
            self.renames[old_cf] = new
        if old_cf in self.excluded:
            self.excluded.discard(old_cf)
            self.excluded.add(new.casefold())
        if old_cf in self.kinds and new.casefold() not in self.kinds:
            self.kinds[new.casefold()] = self.kinds.pop(old_cf)

    def rules(self) -> list[tuple[str, str]]:
        """The renames as folder-name rules for future imports: (folder tag, new name)."""
        return [(self.labels.get(k, k), v) for k, v in self.renames.items() if k != v.casefold()]

    def set_on(self, name: str, on: bool) -> None:
        (self.excluded.discard if on else self.excluded.add)(name.casefold())

    def set_kind(self, name: str, kind: str) -> None:
        self.kinds[name.casefold()] = kind


@dataclass
class ReviewTag:
    name: str
    count: int
    kind: str
    on: bool
    existing: bool                 # already a tag in the library (keeps its kind)
    folders: list[str] = field(default_factory=list)


def _dedupe(names: list[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for n in names:
        if n.casefold() not in seen:
            seen.add(n.casefold())
            out.append(n)
    return out


def _shown(folder: str) -> str:
    return folder.replace("/", " \\ ")


def apply_review(plan: ImportPlan, lib: Library | None, ignore: list[str], choices: TagReview) -> list[ReviewTag]:
    """Rebuild the plan's dates, names and tags from the scan plus ``choices``.

    Returns every proposed tag (excluded ones too, so they can be ticked again), most used first.
    """
    # Dates: undo earlier shifts, then apply the current ones.
    for item in plan.items:
        if item.original_date is not None:
            item.date, item.original_date = item.original_date, None
    shifts = {k.casefold(): v for k, v in choices.shifts.items()}
    for item in plan.items:
        shift = shifts.get(_folder_key(item).casefold())
        d = item.date
        if shift and item.source == "Camera" and d.taken_at and d.source in _CAMERA_DATE_SOURCES:
            item.original_date = d
            item.date = DateResult(shift.apply(d.taken_at), "clock_fixed", "medium")
    finish_names(plan, lib)

    # Tags: from the folder names, with the duplicates' tags joining their kept copy.
    renamed = lambda t: choices.renames.get(t.casefold(), t)  # noqa: E731
    rules = lib.tag_rules() if lib else {}
    folders: dict[str, set[str]] = {}
    for item in plan.items:
        own = folder_tags(item.file.folder_parts, ignore, rules)
        for t in own:
            folders.setdefault(renamed(t).casefold(), set()).add(_folder_key(item))
        item.tags = _dedupe([renamed(t) for t in own])
    for dup in plan.duplicates:
        own = folder_tags(dup.file.folder_parts, ignore, rules)
        for t in own:
            folders.setdefault(renamed(t).casefold(), set()).add(_folder_key(dup))  # type: ignore[arg-type]
        dup.tags = _dedupe([renamed(t) for t in own])
        if dup.kept:
            dup.kept.tags = _dedupe(dup.kept.tags + dup.tags)

    counts: dict[str, list] = {}
    for item in plan.items:
        for t in item.tags:
            counts.setdefault(t.casefold(), [t, 0])[1] += 1
    existing: dict[str, str] = {}
    if lib:
        existing = {name.casefold(): kind for name, kind in lib.conn.execute("SELECT name, kind FROM tags")}
    rows = []
    for cf, (name, n) in counts.items():
        kind = existing.get(cf) or choices.kinds.get(cf, "other")
        rows.append(ReviewTag(
            name=name, count=n, kind=kind, on=cf not in choices.excluded, existing=cf in existing,
            folders=sorted((_shown(f) for f in folders.get(cf, ())), key=str.casefold),
        ))
    rows.sort(key=lambda r: (-r.count, r.name.casefold()))

    if choices.excluded:
        for item in plan.items:
            item.tags = [t for t in item.tags if t.casefold() not in choices.excluded]
        for dup in plan.duplicates:
            dup.tags = [t for t in dup.tags if t.casefold() not in choices.excluded]
    plan.tag_kinds = {r.name.casefold(): r.kind for r in rows if not r.existing}
    count_tags(plan, lib)
    return rows


# ====================================================================== summary


def summary(plan: ImportPlan) -> dict:
    """The numbers on the review screen's cards."""
    items = plan.items
    return {
        "found": len(items) + len(plan.duplicates) + len(plan.unsupported),
        "toMove": len(items),
        "months": len({f"{i.date.taken_at:%Y-%m}" for i in items if i.date.taken_at}),
        "duplicates": len(plan.duplicates),
        "lowConfidence": sum(1 for i in items if i.date.confidence == "low"),
        "undated": sum(1 for i in items if i.date.taken_at is None),
        "unsupported": len(plan.unsupported),
        "videos": sum(1 for i in items if i.file.kind == "video"),
        "bytes": sum(i.file.size for i in items),
    }
