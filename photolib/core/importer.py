"""Import pipeline (CLAUDE.md §5): plan (dry run) -> report -> move -> undo.

Safety (CLAUDE.md §1):
* ``plan_import`` reads only; nothing on disk or in the DB changes.
* Every move is written to ``moves`` *before* it happens (``moved_at`` NULL) and
  marked done in the same transaction that records the item, so a crash leaves
  at most one in-flight move, which ``recover_pending`` puts back.
* Files are never overwritten and never deleted; duplicates go to
  ``<dump>\\_duplicates\\``.
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

from photolib.core import fileops, tagging
from photolib.core.config import (
    DUPLICATES_DIR,
    LIBRARY_DIR,
    UNDATED_DIR,
    ImportConfig,
)
from photolib.core.dates import _WHATSAPP_RE, DateResult, resolve_date
from photolib.core.db import Library, now_iso
from photolib.core.hashing import hash_files, sha1_file
from photolib.core.metadata import Meta, read_metadata
from photolib.core.scanner import ScannedFile, scan
from photolib.core.tags import folder_tags, source_tag, suggest_merges

_CONFIDENCE_RANK = {"high": 0, "medium": 1, "low": 2, None: 3}
_PAIRABLE_EXTS = {".jpg", ".jpeg", ".heic", ".heif"}
_PAIR_TOLERANCE_S = 2
_HASH_BATCH = 64

ProgressFn = Callable[[int, int, str], None]
StopFn = Callable[[], bool]
TallyFn = Callable[[int, int, int], None]  # imported, duplicates set aside, problems so far


@dataclass(eq=False)
class PlannedItem:
    file: ScannedFile
    meta: Meta
    date: DateResult
    source: str | None
    tags: list[str]
    sha1: str | None = None
    target_rel: str = ""
    paired_raw: PlannedItem | None = None
    is_paired_raw: bool = False
    sidecar: Path | None = None
    sidecar_target_rel: str | None = None
    original_date: DateResult | None = None  # before a camera-clock shift from the review


@dataclass(eq=False)
class PlannedDuplicate:
    file: ScannedFile
    sha1: str
    duplicate_of: str  # library rel_path of the item it duplicates (existing or planned)
    tags: list[str]
    kept: PlannedItem | None = None  # the in-dump copy that is imported instead


@dataclass
class ImportPlan:
    dump: Path
    library_root: Path | None
    items: list[PlannedItem] = field(default_factory=list)
    duplicates: list[PlannedDuplicate] = field(default_factory=list)
    junk: list[Path] = field(default_factory=list)
    unsupported: list[Path] = field(default_factory=list)
    tag_counts: dict[str, int] = field(default_factory=dict)
    merge_suggestions: list[list[str]] = field(default_factory=list)
    tag_kinds: dict[str, str] = field(default_factory=dict)  # casefolded name -> kind for new tags


@dataclass
class ImportCheck:
    """Count check after an import: every file the scan planned is accounted for, exactly once."""

    found: int = 0         # photos and videos in the plan (duplicates included)
    imported: int = 0      # in the library at the recorded size, gone from the dump
    duplicates: int = 0    # set aside in Inbox\\Duplicates
    left_in_dump: int = 0  # not moved (an error, or the import was paused); still where it was
    problems: list[str] = field(default_factory=list)

    @property
    def balanced(self) -> bool:
        return self.imported + self.duplicates + self.left_in_dump == self.found

    @property
    def ok(self) -> bool:
        return self.balanced and not self.problems


@dataclass
class ImportResult:
    import_id: int
    status: str
    moved: int = 0
    duplicates_moved: int = 0
    errors: list[str] = field(default_factory=list)
    check: ImportCheck | None = None


@dataclass
class UndoResult:
    restored: int = 0
    errors: list[str] = field(default_factory=list)


# ====================================================================== planning


def _merge_tags(into: list[str], extra: list[str]) -> None:
    seen = {t.casefold() for t in into}
    for t in extra:
        if t.casefold() not in seen:
            seen.add(t.casefold())
            into.append(t)


def _find_duplicates(
    items: list[PlannedItem], lib: Library | None, cfg: ImportConfig,
    tick: Callable[[int, int], None] | None = None,
) -> tuple[list[PlannedItem], list[PlannedDuplicate]]:
    """Group by size, then SHA-1; against the dump itself and the library."""
    lib_sizes: set[int] = set()
    if lib:
        lib_sizes = {r[0] for r in lib.conn.execute("SELECT DISTINCT size FROM items")}
    size_counts = Counter(i.file.size for i in items)
    candidates = [i for i in items if size_counts[i.file.size] > 1 or i.file.size in lib_sizes]
    hashes = hash_files(
        [i.file.path for i in candidates],
        workers=cfg.workers,
        parallel_threshold=cfg.parallel_threshold,
        tick=tick,
    )
    for i in candidates:
        i.sha1 = hashes[i.file.path]

    in_library: dict[str, str] = {}
    if lib and candidates:
        wanted = list({i.sha1 for i in candidates})
        for start in range(0, len(wanted), 500):
            chunk = wanted[start : start + 500]
            marks = ",".join("?" * len(chunk))
            for sha1, rel in lib.conn.execute(
                f"SELECT sha1, rel_path FROM items WHERE deleted_at IS NULL AND sha1 IN ({marks})",
                chunk,
            ):
                in_library.setdefault(sha1, rel)

    groups: dict[str, list[PlannedItem]] = {}
    for i in candidates:
        groups.setdefault(i.sha1 or "", []).append(i)

    raw_keys = {_pair_key(i) for i in items if i.file.kind == "raw"}
    dup_items: set[int] = set()
    duplicates: list[PlannedDuplicate] = []
    for sha1, group in groups.items():
        if sha1 in in_library:
            for d in group:
                dup_items.add(id(d))
                duplicates.append(PlannedDuplicate(d.file, sha1, in_library[sha1], list(d.tags)))
            continue
        if len(group) < 2:
            continue
        # Keep the best-dated copy; then the one with its RAW alongside (so the pair survives).
        group.sort(
            key=lambda i: (
                _CONFIDENCE_RANK[i.date.confidence],
                _pair_key(i) not in raw_keys,
                i.file.relpath.as_posix().casefold(),
            )
        )
        kept, rest = group[0], group[1:]
        for d in rest:
            dup_items.add(id(d))
            _merge_tags(kept.tags, d.tags)
            # duplicate_of is filled in once the kept item has its library name
            duplicates.append(PlannedDuplicate(d.file, sha1, "", list(d.tags), kept=kept))

    remaining = [i for i in items if id(i) not in dup_items]
    return remaining, duplicates


def _pair_key(i: PlannedItem) -> tuple[str, str]:
    return i.file.relpath.parent.as_posix().casefold(), i.file.path.stem.casefold()


def _pair_raws(items: list[PlannedItem]) -> None:
    by_key: dict[tuple[str, str], list[PlannedItem]] = {}
    for i in items:
        by_key.setdefault(_pair_key(i), []).append(i)
    for group in by_key.values():
        raws = [i for i in group if i.file.kind == "raw"]
        jpgs = [i for i in group if i.file.path.suffix.lower() in _PAIRABLE_EXTS]
        if len(raws) != 1 or len(jpgs) != 1:
            continue
        raw, jpg = raws[0], jpgs[0]
        if raw.date.source in ("exif", "video", "xml") and jpg.date.taken_at and raw.date.taken_at:
            if abs((raw.date.taken_at - jpg.date.taken_at).total_seconds()) > _PAIR_TOLERANCE_S:
                continue
        else:
            raw.date = jpg.date  # RAW without a readable date takes its JPG's
        jpg.paired_raw = raw
        raw.is_paired_raw = True


class _NameAllocator:
    """Unique library paths; checks the DB, the disk, and this plan (case-insensitive)."""

    def __init__(self, lib: Library | None) -> None:
        self.lib = lib
        self.taken: set[str] = set()
        if lib:
            self.taken = {r[0].casefold() for r in lib.conn.execute("SELECT rel_path FROM items")}

    def _free(self, rel: str) -> bool:
        if rel.casefold() in self.taken:
            return False
        if self.lib and fileops.long_path(self.lib.root / rel).exists():
            return False
        return True

    def allocate(self, folder: str, base: str, exts: list[str]) -> str:
        n, stem = 1, base
        while not all(self._free(f"{folder}/{stem}{ext}") for ext in exts):
            n += 1
            stem = f"{base}_{n}"
        for ext in exts:
            self.taken.add(f"{folder}/{stem}{ext}".casefold())
        return f"{folder}/{stem}"


def _assign_names(items: list[PlannedItem], lib: Library | None) -> None:
    alloc = _NameAllocator(lib)
    order = sorted(
        (i for i in items if not i.is_paired_raw),
        key=lambda i: (i.date.taken_at is None, i.date.taken_at or datetime.min, i.file.relpath.as_posix().casefold()),
    )
    for item in order:
        dt = item.date.taken_at
        ext = item.file.path.suffix.lower()
        if dt is None:
            folder = f"{LIBRARY_DIR}/{UNDATED_DIR}"
            base = item.file.path.stem
        else:
            folder = f"{LIBRARY_DIR}/{dt:%Y}/{dt:%Y-%m}"
            wa = _WHATSAPP_RE.match(item.file.path.name)
            base = f"{dt:%Y%m%d}_WA{wa.group(2)}" if wa else f"{dt:%Y%m%d_%H%M%S}"
        exts = [ext]
        if item.paired_raw:
            exts.append(item.paired_raw.file.path.suffix.lower())
        if item.sidecar:
            exts.append(item.sidecar.suffix.lower())
        stem = alloc.allocate(folder, base, exts)
        item.target_rel = stem + ext
        if item.paired_raw:
            item.paired_raw.target_rel = stem + exts[1]
        if item.sidecar:
            item.sidecar_target_rel = stem + exts[-1]


def plan_import(
    dump: Path, lib: Library | None, cfg: ImportConfig, *, stage: Callable[[str], None] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> ImportPlan:
    """Work out everything an import would do. Reads only.

    ``stage`` hears what it is doing; ``progress(done, total)`` how far that step has got
    (total 0 while the folder is still being looked through and the total isn't known yet).
    """
    say = stage or (lambda _text: None)
    tick = progress or (lambda _done, _total: None)
    say("Looking through the folder")
    scanned = scan(dump, found=lambda n: tick(n, 0))
    dump = fileops.plain_path(fileops.long_path(dump))
    ignore = lib.tag_ignore() if lib else cfg.tag_ignore
    rules = lib.tag_rules() if lib else {}  # folder-name rules: "Diwali pics" -> "Diwali"

    say(f"Reading dates of {len(scanned.files):,} files")
    metas = read_metadata(
        [(f.path, f.kind, scanned.sidecars.get(f.path)) for f in scanned.files], cfg, tick
    )
    items: list[PlannedItem] = []
    for f in scanned.files:
        meta = metas.get(f.path, Meta())
        items.append(
            PlannedItem(
                file=f,
                meta=meta,
                date=resolve_date(meta, f.path.name, f.folder_parts, f.mtime),
                source=source_tag(f.path.name, meta.make),
                tags=folder_tags(f.folder_parts, ignore, rules),
                sidecar=scanned.sidecars.get(f.path),
            )
        )

    say("Finding duplicates")
    tick(0, 0)
    items, duplicates = _find_duplicates(items, lib, cfg, tick)
    say("Sorting into months")
    _pair_raws(items)
    _assign_names(items, lib)
    plan = ImportPlan(
        dump=dump,
        library_root=lib.root if lib else None,
        items=items,
        duplicates=duplicates,
        junk=scanned.junk,
        unsupported=scanned.unsupported,
    )
    finish_names(plan, lib, assign=False)
    count_tags(plan, lib)
    return plan


def finish_names(plan: ImportPlan, lib: Library | None, *, assign: bool = True) -> None:
    """(Re)assign library names after dates changed, and sort the plan by date."""
    if assign:
        _assign_names(plan.items, lib)
    for dup in plan.duplicates:
        if dup.kept:
            dup.duplicate_of = dup.kept.target_rel
    plan.items.sort(key=lambda i: (i.date.taken_at is None, i.date.taken_at or datetime.min, i.target_rel))


def count_tags(plan: ImportPlan, lib: Library | None) -> None:
    """Fill ``tag_counts`` (most used first) and ``merge_suggestions`` from the items' tags."""
    counts: dict[str, list] = {}
    for i in plan.items:
        for t in i.tags:
            entry = counts.setdefault(t.casefold(), [t, 0])
            entry[1] += 1
    plan.tag_counts = {name: n for name, n in sorted(counts.values(), key=lambda e: (-e[1], e[0].casefold()))}
    names = list(plan.tag_counts)
    if lib:
        names += [r[0] for r in lib.conn.execute("SELECT name FROM tags ORDER BY name")]
    planned = {n.casefold() for n in plan.tag_counts}
    plan.merge_suggestions = [g for g in suggest_merges(names) if any(n.casefold() in planned for n in g)]


# ====================================================================== report


def _human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _listing(lines: list[str], title: str, entries: list[str], limit: int) -> None:
    if not entries:
        return
    lines += ["", f"{title}:"]
    lines += [f"  {e}" for e in entries[:limit]]
    if len(entries) > limit:
        lines.append(f"  ... and {len(entries) - limit} more")


def format_report(plan: ImportPlan, *, limit: int = 25) -> str:
    items = plan.items
    kinds = Counter(i.file.kind for i in items)
    undated = [i for i in items if i.date.taken_at is None]
    low = [i for i in items if i.date.confidence == "low"]
    pairs = sum(1 for i in items if i.paired_raw)
    total = sum(i.file.size for i in items)

    lines = [
        f"Import plan for {plan.dump}",
        "",
        f"Files to import: {len(items)}  (photos {kinds['photo']}, RAW {kinds['raw']}, "
        f"videos {kinds['video']}; {_human_size(total)})",
        f"RAW+JPG pairs: {pairs}",
        f"Duplicates: {len(plan.duplicates)}  (moved to {DUPLICATES_DIR}, not imported)",
        f"Undated: {len(undated)}",
        f"Low-confidence dates: {len(low)}",
        f"Unsupported (left in dump): {len(plan.unsupported)}",
        f"Junk skipped: {len(plan.junk)}",
    ]

    months = Counter(
        f"{i.date.taken_at:%Y-%m}" if i.date.taken_at else "Undated" for i in items
    )
    lines += ["", "Files per month:"]
    lines += [f"  {m}: {n}" for m, n in sorted(months.items(), key=lambda kv: (kv[0] == "Undated", kv[0]))]

    sources = Counter(i.date.source or "none" for i in items)
    lines += ["", "Date sources: " + ", ".join(f"{s} {n}" for s, n in sources.most_common())]

    _listing(lines, "Proposed tags (items)", [f"{t}  {n}" for t, n in plan.tag_counts.items()], limit * 4)
    _listing(lines, "Merge suggestions", [" / ".join(g) for g in plan.merge_suggestions], limit)
    _listing(
        lines,
        "Duplicates",
        [f"{d.file.relpath.as_posix()}  =  {d.duplicate_of}" for d in plan.duplicates],
        limit,
    )
    _listing(lines, "Undated", [i.file.relpath.as_posix() for i in undated], limit)
    _listing(
        lines,
        "Low-confidence dates",
        [f"{i.file.relpath.as_posix()}  ->  {i.date.taken_at:%Y-%m-%d %H:%M} ({i.date.source})" for i in low],
        limit,
    )
    _listing(
        lines,
        "Unsupported (left in dump)",
        [p.relative_to(plan.dump).as_posix() for p in plan.unsupported],
        limit,
    )
    return "\n".join(lines)


# ====================================================================== moving


def _ensure_tag(conn: sqlite3.Connection, name: str, kind: str) -> int:
    # the same rules as tagging by hand: a kind chosen in the import review applies to an
    # existing tag too, and source tags keep their kind
    return tagging.ensure_tag(conn, name, kind)[0]


def _add_tags(conn: sqlite3.Connection, item_id: int, tags: list[str], source: str, kind: str, import_id: int) -> None:
    for t in tags:
        conn.execute(
            "INSERT OR IGNORE INTO item_tags(item_id, tag_id, source, import_id) VALUES (?, ?, ?, ?)",
            (item_id, _ensure_tag(conn, t, kind), source, import_id),
        )


def _start_move(conn: sqlite3.Connection, import_id: int, src: Path, dst: Path, sha1: str) -> int:
    move_id = conn.execute(
        "INSERT INTO moves(import_id, from_path, to_path, sha1) VALUES (?, ?, ?, ?)",
        (import_id, str(src), str(dst), sha1),
    ).lastrowid
    conn.commit()  # logged before the file moves
    return move_id


def _logged_move(
    lib: Library, import_id: int, src: Path, dst: Path, size: int, sha1: str, errors: list[str]
) -> int | None:
    """Move with an undo-log row. Returns the move id (still uncommitted) or None."""
    move_id = _start_move(lib.conn, import_id, src, dst, sha1)
    try:
        fileops.move_file(src, dst, size, sha1)
    except (fileops.MoveError, OSError) as exc:
        lib.conn.execute("DELETE FROM moves WHERE id = ?", (move_id,))
        lib.conn.commit()
        errors.append(f"{src}: {exc}")
        return None
    lib.conn.execute("UPDATE moves SET moved_at = ? WHERE id = ?", (now_iso(), move_id))
    if lib.library_dir in Path(dst).parents:
        # The library is the app's to manage: a read-only file there could not be backed up
        # into _Removed, undone across drives, or tidied later. Duplicates keep their flag.
        try:
            fileops.clear_read_only(dst)
        except OSError as exc:
            errors.append(f"{dst}: moved, but its read-only flag could not be cleared ({exc})")
    return move_id


def _add_folder_tags(conn: sqlite3.Connection, item_id: int, tags: list[str], kinds: dict[str, str], import_id: int) -> None:
    for t in tags:
        _add_tags(conn, item_id, [t], "folder", kinds.get(t.casefold(), "other"), import_id)


def _import_one(
    lib: Library, import_id: int, item: PlannedItem, paired_raw_id: int | None, errors: list[str],
    kinds: dict[str, str] | None = None,
) -> int | None:
    f = item.file
    assert item.sha1
    dst = lib.root / item.target_rel
    if _logged_move(lib, import_id, f.path, dst, f.size, item.sha1, errors) is None:
        return None
    conn = lib.conn
    item_id = conn.execute(
        """INSERT INTO items(rel_path, filename, original_name, original_relpath, kind, taken_at,
               date_source, date_confidence, size, sha1, width, height, duration, camera, source,
               paired_raw_id, on_laptop, added_at, import_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
        (
            item.target_rel,
            PurePosixPath(item.target_rel).name,
            f.path.name,
            f.relpath.as_posix(),
            f.kind,
            item.date.taken_at.isoformat() if item.date.taken_at else None,
            item.date.source,
            item.date.confidence,
            f.size,
            item.sha1,
            item.meta.width,
            item.meta.height,
            item.meta.duration,
            item.meta.camera,
            item.source,
            paired_raw_id,
            now_iso(),
            import_id,
        ),
    ).lastrowid
    # The source tag first: a folder called "WhatsApp" then joins the WhatsApp source album
    # instead of creating a plain "WhatsApp" tag that the source tag would have to reuse.
    if item.source:
        _add_tags(conn, item_id, [item.source], "auto", "source", import_id)
    _add_folder_tags(conn, item_id, item.tags, kinds or {}, import_id)
    conn.commit()  # move marked done + item recorded, atomically
    return item_id


def _duplicate_target(dump: Path, relpath: PurePosixPath) -> Path:
    base = dump / DUPLICATES_DIR / relpath
    target, n = base, 1
    while fileops.long_path(target).exists():
        n += 1
        target = base.with_name(f"{base.stem}_{n}{base.suffix}")
    return target


def _resumable_import(lib: Library, dump: Path) -> int:
    row = lib.conn.execute(
        "SELECT id FROM imports WHERE dump_path = ? AND status IN ('running', 'interrupted') "
        "ORDER BY id DESC LIMIT 1",
        (str(dump),),
    ).fetchone()
    if row:
        lib.conn.execute("UPDATE imports SET status = 'running' WHERE id = ?", (row[0],))
        lib.conn.commit()
        return row[0]
    import_id = lib.conn.execute(
        "INSERT INTO imports(started_at, dump_path, file_count, status) VALUES (?, ?, 0, 'running')",
        (now_iso(), str(dump)),
    ).lastrowid
    lib.conn.commit()
    return import_id


def execute_plan(
    plan: ImportPlan,
    lib: Library,
    cfg: ImportConfig,
    *,
    should_stop: StopFn | None = None,
    progress: ProgressFn | None = None,
    tally: TallyFn | None = None,
) -> ImportResult:
    """Carry out an approved plan. Interrupt with ``should_stop``; run again to resume.

    Ends with a count check (``result.check``): every planned file must be in the library,
    in ``_duplicates`` or still in the dump. Anything else is reported as a problem."""
    lib.require_writable("importing")
    if plan.library_root != lib.root:
        raise ValueError("plan was made for a different library")
    import_id = _resumable_import(lib, plan.dump)
    result = ImportResult(import_id=import_id, status="running")
    stopped = False
    touched_dirs: set[Path] = set()

    units = [[i.paired_raw, i] if i.paired_raw else [i] for i in plan.items if not i.is_paired_raw]
    total = len(plan.items) + len(plan.duplicates)
    done = 0

    for start in range(0, len(units), _HASH_BATCH):
        batch = units[start : start + _HASH_BATCH]
        need = [i.file.path for unit in batch for i in unit if i.sha1 is None]
        if need:
            hashes = hash_files(need, workers=cfg.workers, parallel_threshold=cfg.parallel_threshold)
            for unit in batch:
                for i in unit:
                    i.sha1 = i.sha1 or hashes[i.file.path]
        for unit in batch:
            if should_stop and should_stop():
                stopped = True
                break
            raw_id = None
            for item in unit:
                item_id = _import_one(lib, import_id, item, raw_id if item is unit[-1] else None, result.errors,
                                      plan.tag_kinds)
                done += 1
                if item_id is None:
                    if tally:
                        tally(result.moved, result.duplicates_moved, len(result.errors))
                    continue
                result.moved += 1
                touched_dirs.add(item.file.path.parent)
                if item.is_paired_raw:
                    raw_id = item_id
                if item.sidecar and item.sidecar_target_rel:
                    sc = item.sidecar
                    size = fileops.long_path(sc).stat().st_size
                    if _logged_move(lib, import_id, sc, lib.root / item.sidecar_target_rel, size, sha1_file(sc), result.errors):
                        lib.conn.commit()
                if progress:
                    progress(done, total, item.file.relpath.as_posix())
                if tally:
                    tally(result.moved, result.duplicates_moved, len(result.errors))
        if stopped:
            break

    if not stopped:
        for dup in plan.duplicates:
            if should_stop and should_stop():
                stopped = True
                break
            done += 1
            row = lib.conn.execute(
                "SELECT id, sha1 FROM items WHERE rel_path = ? AND deleted_at IS NULL", (dup.duplicate_of,)
            ).fetchone()
            if not row:  # the original did not make it into the library; keep this one for next time
                result.errors.append(f"{dup.file.path}: original {dup.duplicate_of} not imported; left in dump")
                continue
            # _duplicates is emptied by hand, so it must only ever hold true copies: hash again
            # now, in case the file changed after the scan.
            try:
                current = sha1_file(fileops.long_path(dup.file.path))
            except OSError as exc:
                result.errors.append(f"{dup.file.path}: {exc}; left in dump")
                continue
            if current != row[1]:
                result.errors.append(f"{dup.file.path}: changed since the scan, no longer a copy of "
                                     f"{dup.duplicate_of}; left in dump")
                continue
            target = _duplicate_target(plan.dump, dup.file.relpath)
            if _logged_move(lib, import_id, dup.file.path, target, dup.file.size, current, result.errors) is None:
                continue
            _add_folder_tags(lib.conn, row[0], dup.tags, plan.tag_kinds, import_id)
            lib.conn.commit()
            result.duplicates_moved += 1
            touched_dirs.add(dup.file.path.parent)
            if progress:
                progress(done, total, dup.file.relpath.as_posix())
            if tally:
                tally(result.moved, result.duplicates_moved, len(result.errors))

    for d in sorted(touched_dirs, key=lambda p: len(p.parts), reverse=True):
        fileops.remove_empty_dirs(d, plan.dump)

    result.status = "interrupted" if stopped else "done"
    result.check = check_import(lib, plan, import_id)
    result.errors += [f"COUNT CHECK: {p}" for p in result.check.problems]
    if not result.check.balanced:
        result.errors.append(
            f"COUNT CHECK: {result.check.found} planned, but {result.check.imported} imported + "
            f"{result.check.duplicates} duplicates + {result.check.left_in_dump} left in the dump")
    count = lib.conn.execute("SELECT COUNT(*) FROM items WHERE import_id = ?", (import_id,)).fetchone()[0]
    lib.conn.execute(
        "UPDATE imports SET status = ?, file_count = ?, finished_at = ? WHERE id = ?",
        (result.status, count, None if stopped else now_iso(), import_id),
    )
    lib.conn.commit()
    return result


def check_import(lib: Library, plan: ImportPlan, import_id: int) -> ImportCheck:
    """Account for every file of ``plan`` after ``execute_plan`` (read-only).

    Each planned photo or video must be in exactly one place: in the library (recorded in
    ``items`` for this import, at its size, and gone from the dump), in ``_duplicates``
    (a logged move), or still in the dump. A file in none of these, or in two, is a problem.
    """
    chk = ImportCheck(found=len(plan.items) + len(plan.duplicates))
    conn = lib.conn

    def in_dump(path: Path, size: int) -> bool:
        lp = fileops.long_path(path)
        return lp.is_file() and lp.stat().st_size == size

    for item in plan.items:
        f = item.file
        row = conn.execute(
            "SELECT rel_path, size FROM items WHERE import_id = ? AND original_relpath = ? AND sha1 IS ? "
            "AND deleted_at IS NULL", (import_id, f.relpath.as_posix(), item.sha1)).fetchone()
        still_there = in_dump(f.path, f.size)
        if row:
            lp = fileops.long_path(lib.root / row[0])
            if not lp.is_file() or lp.stat().st_size != row[1]:
                chk.problems.append(f"{row[0]} is recorded but missing or the wrong size")
            elif still_there:
                chk.problems.append(f"{f.relpath.as_posix()} is both in the library ({row[0]}) and in the dump")
            else:
                chk.imported += 1
        elif still_there:
            chk.left_in_dump += 1
        else:
            chk.problems.append(f"{f.relpath.as_posix()} is neither in the library nor in the dump")

    for dup in plan.duplicates:
        f = dup.file
        row = conn.execute(
            "SELECT to_path FROM moves WHERE import_id = ? AND from_path = ? AND moved_at IS NOT NULL "
            "AND undone_at IS NULL ORDER BY id DESC LIMIT 1", (import_id, str(f.path))).fetchone()
        still_there = in_dump(f.path, f.size)
        if row and in_dump(Path(row[0]), f.size) and not still_there:
            chk.duplicates += 1
        elif still_there and not row:
            chk.left_in_dump += 1
        else:
            chk.problems.append(f"duplicate {f.relpath.as_posix()} is not where the move log says")
    return chk


# ====================================================================== recovery / undo


def recover_pending(lib: Library) -> list[str]:
    """Settle moves that were in flight when the app stopped. Returns what was done."""
    if lib.is_backup_copy:
        return []  # a drive's copy never has its own imports; the laptop settles them
    actions: list[str] = []
    rows = lib.conn.execute(
        "SELECT id, from_path, to_path, sha1 FROM moves WHERE moved_at IS NULL AND undone_at IS NULL"
    ).fetchall()
    for move_id, frm, to, sha1 in rows:
        src, dst = Path(frm), Path(to)
        lsrc, ldst = fileops.long_path(src), fileops.long_path(dst)
        src_ok = lsrc.is_file()
        dst_ok = ldst.is_file()
        if src_ok and not dst_ok:
            actions.append(f"move never happened: {src}")
        elif dst_ok and not src_ok:
            if sha1_file(ldst) != sha1:
                actions.append(f"CHECK BY HAND: {dst} does not match the logged hash; left alone")
                continue
            fileops.move_file(dst, src, ldst.stat().st_size, sha1)
            fileops.remove_empty_dirs(dst.parent, lib.root)
            actions.append(f"moved back to the dump: {src}")
        elif src_ok and dst_ok:
            # Remove the target only if it is provably our (possibly unfinished) copy of the
            # untouched source. Anything else at that name is not ours to delete.
            if sha1_file(lsrc) != sha1 or not fileops.is_copy_of(ldst, lsrc):
                actions.append(f"CHECK BY HAND: both {src} and {dst} exist; left alone")
                continue
            ldst.unlink()  # our unfinished copy; the verified original is still in the dump
            actions.append(f"removed unfinished copy: {dst}")
        else:
            actions.append(f"CHECK BY HAND: neither {src} nor {dst} exists")
            continue
        lib.conn.execute("DELETE FROM moves WHERE id = ?", (move_id,))
        lib.conn.commit()
    return actions


def undo_import(lib: Library, import_id: int) -> UndoResult:
    """Move every file of an import back to where it came from and forget its items."""
    lib.require_writable("undoing an import")
    result = UndoResult()
    conn = lib.conn
    row = conn.execute("SELECT dump_path FROM imports WHERE id = ?", (import_id,)).fetchone()
    if not row:
        result.errors.append(f"no import with id {import_id}")
        return result
    dump = Path(row[0])
    touched_tags = {r[0] for r in conn.execute(
        "SELECT DISTINCT it.tag_id FROM item_tags it LEFT JOIN items i ON i.id = it.item_id "
        "WHERE it.import_id = ? OR i.import_id = ?", (import_id, import_id))}

    moves = conn.execute(
        "SELECT id, from_path, to_path, sha1 FROM moves "
        "WHERE import_id = ? AND moved_at IS NOT NULL AND undone_at IS NULL ORDER BY id DESC",
        (import_id,),
    ).fetchall()
    for move_id, frm, to, sha1 in moves:
        src, dst = Path(to), Path(frm)  # moving back
        lsrc = fileops.long_path(src)
        if not lsrc.is_file():
            result.errors.append(f"missing, cannot move back: {src}")
            continue
        if fileops.long_path(dst).exists():
            result.errors.append(f"{dst} exists again; not overwriting it with {src}")
            continue
        if sha1_file(lsrc) != sha1:
            result.errors.append(f"{src} changed since import; left alone")
            continue
        try:
            fileops.move_file(src, dst, lsrc.stat().st_size, sha1)
        except (fileops.MoveError, OSError) as exc:
            result.errors.append(f"{src}: {exc}")
            continue
        try:
            rel = src.relative_to(lib.root).as_posix()
        except ValueError:
            rel = None
        if rel:
            # Its backup copies stay on the drives; the next sync moves them to _Removed.
            conn.execute(
                "DELETE FROM backup_files WHERE item_id IN "
                "(SELECT id FROM items WHERE rel_path = ? AND import_id = ?)", (rel, import_id))
            conn.execute("DELETE FROM items WHERE rel_path = ? AND import_id = ?", (rel, import_id))
        conn.execute("UPDATE moves SET undone_at = ? WHERE id = ?", (now_iso(), move_id))
        conn.commit()
        result.restored += 1
        stop = lib.library_dir if lib.library_dir in src.parents else dump
        fileops.remove_empty_dirs(src.parent, stop)

    # Tags this import added to older items (from duplicates). Items of this import that
    # could not be moved back keep theirs.
    conn.execute(
        "DELETE FROM item_tags WHERE import_id = ? "
        "AND item_id NOT IN (SELECT id FROM items WHERE import_id = ?)",
        (import_id, import_id),
    )
    for tag_id in touched_tags:
        conn.execute(
            "DELETE FROM tags WHERE id = ? AND NOT EXISTS (SELECT 1 FROM item_tags WHERE tag_id = ?)",
            (tag_id, tag_id),
        )
    remaining = conn.execute("SELECT COUNT(*) FROM items WHERE import_id = ?", (import_id,)).fetchone()[0]
    status = "undone" if not result.errors else "undo incomplete"
    conn.execute(
        "UPDATE imports SET status = ?, file_count = ? WHERE id = ?", (status, remaining, import_id)
    )
    conn.commit()
    return result
