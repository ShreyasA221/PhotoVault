"""Backup drives (CLAUDE.md §7).

Each drive holds ``PhotoArchive\\`` with a ``.photoapp-backup-id`` file (a UUID). Drives are
recognised by that ID, never by drive letter. A sync copies what is missing, verifies every
copy's SHA-1 and records it in ``backup_files``; nothing on a drive is ever deleted - anything
the library no longer has moves to ``PhotoArchive\\_Removed\\``. A video leaves the laptop only
once its SHA-1 is verified on both drives.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from photolib.core import fileops, thumbs
from photolib.core.config import APP_DIR, LIBRARY_DIR
from photolib.core.db import Library, now_iso
from photolib.core.hashing import sha1_file

ARCHIVE_DIR = "PhotoArchive"
ID_FILE = ".photoapp-backup-id"
REMOVED_DIR = "_Removed"
DB_COPY = "library.db"
PARTIAL_SUFFIX = ".photoapp-partial"
MAX_TARGETS = 2
STALE_DAYS = 60
DEFAULT_LABELS = ("Drive A", "Drive B")
_COMMIT_EVERY = 25

Progress = Callable[[int, int, str], None]


class BackupError(Exception):
    pass


class NotEnoughSpace(BackupError):
    def __init__(self, needed: int, free: int) -> None:
        self.needed, self.free = needed, free
        super().__init__(
            f"Not enough free space on the drive: the sync needs {human_size(needed)}, "
            f"the drive has {human_size(free)}. Free up {human_size(needed - free)} more."
        )


def human_size(n: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if abs(n) < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


@dataclass(frozen=True)
class Target:
    id: int
    uuid: str
    label: str
    last_sync_at: str | None


@dataclass(frozen=True)
class ConnectedDrive:
    target: Target
    archive: Path  # <drive>\PhotoArchive


@dataclass
class SyncResult:
    copied: int = 0
    adopted: int = 0       # already on the drive; hashed and recorded
    removed: int = 0       # moved to _Removed
    extras: int = 0        # non-item files (camera sidecars) copied
    offloaded: int = 0
    bytes_copied: int = 0
    stopped: bool = False
    failed: list[str] = field(default_factory=list)
    unavailable: list[str] = field(default_factory=list)  # offloaded and not on this drive


@dataclass
class VerifyResult:
    ok: int = 0
    missing: list[str] = field(default_factory=list)
    damaged: list[str] = field(default_factory=list)
    stopped: bool = False


@dataclass
class OffloadResult:
    offloaded: int = 0
    skipped: list[str] = field(default_factory=list)
    no_poster: int = 0


# ====================================================================== drives


def free_space(path: Path) -> int:
    return shutil.disk_usage(fileops.long_path(path)).free


def read_drive_id(archive: Path) -> str | None:
    try:
        text = (archive / ID_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text or None


def list_targets(conn: sqlite3.Connection) -> list[Target]:
    return [Target(*r) for r in conn.execute(
        "SELECT id, drive_uuid, label, last_sync_at FROM backup_targets ORDER BY id")]


def _archive_for(location: Path) -> Path:
    location = Path(location).resolve()
    return location if location.name.casefold() == ARCHIVE_DIR.casefold() else location / ARCHIVE_DIR


def _tail(archive: Path) -> str:
    """The archive path without its drive, so a drive found under another letter still matches."""
    return archive.relative_to(archive.anchor).as_posix()


def add_target(lib: Library, location: Path, label: str | None = None) -> Target:
    """Make ``location`` (a drive root or folder) a backup target; returns the known target if it is one."""
    archive = _archive_for(location)
    root = lib.root.resolve()
    if archive == root or root in archive.parents or archive in root.parents:
        raise BackupError("A backup must be on a separate drive, not inside the library.")
    targets = list_targets(lib.conn)
    existing = read_drive_id(archive)
    for t in targets:
        if existing and t.uuid == existing:
            _remember_path(lib.conn, t.uuid, archive)
            return t
    if len(targets) >= MAX_TARGETS:
        raise BackupError(f"There are already {MAX_TARGETS} backup drives.")
    drive_id = existing
    if not drive_id:
        drive_id = str(uuid.uuid4())
        archive.mkdir(parents=True, exist_ok=True)
        with open(archive / ID_FILE, "x", encoding="utf-8") as fh:
            fh.write(drive_id + "\n")
    used = {t.label for t in targets}
    label = (label or "").strip() or next((n for n in DEFAULT_LABELS if n not in used), f"Drive {len(targets) + 1}")
    cur = lib.conn.execute("INSERT INTO backup_targets(drive_uuid, label) VALUES (?, ?)", (drive_id, label))
    _remember_path(lib.conn, drive_id, archive)
    lib.conn.commit()
    return Target(cur.lastrowid, drive_id, label, None)


def _remember_path(conn: sqlite3.Connection, drive_id: str, archive: Path) -> None:
    conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)",
                 (f"backup_tail:{drive_id}", _tail(archive)))
    conn.commit()


def rename_target(conn: sqlite3.Connection, target_id: int, label: str) -> None:
    label = label.strip()
    if not label:
        raise ValueError("empty name")
    conn.execute("UPDATE backup_targets SET label = ? WHERE id = ?", (label, target_id))
    conn.commit()


def candidate_roots() -> list[Path]:
    """Drive roots to look on (every mounted drive on Windows)."""
    lister = getattr(os, "listdrives", None)
    if lister is None:
        return [Path("/media"), Path("/Volumes")]
    try:
        return [Path(d) for d in lister()]
    except OSError:
        return []


def known_tails(conn: sqlite3.Connection) -> list[str]:
    return sorted(r[0] for r in conn.execute("SELECT value FROM settings WHERE key LIKE 'backup_tail:%'"))


def probe(targets: list[Target], tails: list[str], roots: list[Path] | None = None) -> list[ConnectedDrive]:
    """Which targets are plugged in. Touches only the drives, so it can run on any thread."""
    if not targets:
        return []
    by_id = {t.uuid: t for t in targets}
    found: dict[int, ConnectedDrive] = {}
    for root in roots if roots is not None else candidate_roots():
        for archive in [root / ARCHIVE_DIR, *(root / t for t in tails)]:
            try:
                drive_id = read_drive_id(archive)
            except OSError:  # e.g. an empty card reader
                continue
            t = by_id.get(drive_id or "")
            if t and t.id not in found:
                found[t.id] = ConnectedDrive(t, archive)
    return [found[t.id] for t in targets if t.id in found]


def find_connected(lib: Library, roots: list[Path] | None = None) -> list[ConnectedDrive]:
    """Known backup drives that are plugged in, in target order."""
    return probe(list_targets(lib.conn), known_tails(lib.conn), roots)


def _days_text(days: int) -> str:
    return "Today" if days <= 0 else "Yesterday" if days == 1 else f"{days} days ago"


def drive_status(lib: Library, connected: list[ConnectedDrive], now: datetime | None = None) -> list[dict]:
    """One dict per target for the sidebar and the Backup page."""
    now = now or datetime.now()
    live = {d.target.id: d for d in connected}
    total = lib.conn.execute("SELECT COUNT(*) FROM items WHERE deleted_at IS NULL").fetchone()[0]
    out = []
    for t in list_targets(lib.conn):
        days = -1
        if t.last_sync_at:
            days = (now.date() - datetime.fromisoformat(t.last_sync_at).date()).days
        copies = lib.conn.execute(
            "SELECT COUNT(*) FROM backup_files bf JOIN items i ON i.id = bf.item_id "
            "WHERE bf.target_id = ? AND bf.verified_at IS NOT NULL AND bf.sha1 = i.sha1 AND i.deleted_at IS NULL",
            (t.id,),
        ).fetchone()[0]
        d = live.get(t.id)
        out.append({
            "id": t.id,
            "label": t.label,
            "connected": d is not None,
            "path": str(fileops.plain_path(d.archive)) if d else "",
            "lastSync": "Never synced" if days < 0 else _days_text(days),
            "days": days,
            "stale": days < 0 or days > STALE_DAYS,
            "copies": copies,
            "total": total,
        })
    return out


# ====================================================================== sync helpers


def _walk(top: Path, prefix: str) -> tuple[dict[str, tuple[str, int]], list[Path]]:
    """Files under ``top``: casefolded rel -> (rel, size), plus leftover partial copies."""
    files: dict[str, tuple[str, int]] = {}
    partial: list[Path] = []
    ltop = fileops.long_path(top)
    if not ltop.is_dir():
        return files, partial
    for dirpath, _dirs, names in os.walk(ltop):
        d = Path(dirpath)
        for name in names:
            p = d / name
            if name.endswith(PARTIAL_SUFFIX):
                partial.append(p)
                continue
            rel = f"{prefix}/{p.relative_to(ltop).as_posix()}"
            try:
                files[rel.casefold()] = (rel, p.stat().st_size)
            except OSError:
                continue
    return files, partial


def _free_name(path: Path) -> Path:
    if not fileops.long_path(path).exists():
        return path
    n = 2
    while True:
        cand = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not fileops.long_path(cand).exists():
            return cand
        n += 1


def _to_removed(archive: Path, rel: str) -> None:
    """Move a drive file into _Removed\\ (same drive, never overwrites)."""
    src = fileops.long_path(archive / rel)
    dst = _free_name(archive / REMOVED_DIR / rel)
    ldst = fileops.long_path(dst)
    ldst.parent.mkdir(parents=True, exist_ok=True)
    os.rename(src, ldst)
    fileops.remove_empty_dirs(src.parent, archive / LIBRARY_DIR)


def _copy_verified(src: Path, dst: Path, size: int, sha1: str | None) -> str:
    """Copy via a partial file, check size and SHA-1, then put it in place. Returns the SHA-1."""
    lsrc, ldst = fileops.long_path(src), fileops.long_path(dst)
    tmp = ldst.with_name(ldst.name + PARTIAL_SUFFIX)
    if ldst.exists():
        raise BackupError(f"already on the drive, not overwriting: {dst}")
    ldst.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy2(lsrc, tmp)
        if tmp.stat().st_size != size:
            raise BackupError(f"size check failed after copying {src}")
        digest = sha1_file(tmp)
        if sha1 is not None and digest != sha1:
            raise BackupError(f"SHA-1 check failed after copying {src} (the laptop copy may be damaged)")
        os.rename(tmp, ldst)
    except BaseException:
        if tmp.exists():
            tmp.unlink()  # our own unfinished copy
        raise
    return digest


def _record(conn: sqlite3.Connection, target_id: int, item_id: int, sha1: str) -> None:
    ts = now_iso()
    conn.execute(
        "INSERT OR REPLACE INTO backup_files(target_id, item_id, sha1, copied_at, verified_at) VALUES (?, ?, ?, ?, ?)",
        (target_id, item_id, sha1, ts, ts),
    )


def copy_database(lib: Library, archive: Path) -> None:
    """Put a consistent copy of library.db on the drive (replacing the previous copy)."""
    tmp = archive / (DB_COPY + PARTIAL_SUFFIX)
    if tmp.exists():
        tmp.unlink()
    dest = sqlite3.connect(tmp)
    try:
        lib.conn.commit()
        lib.conn.backup(dest)
        dest.execute("PRAGMA journal_mode=DELETE")  # one self-contained file on the drive
    finally:
        dest.close()
    os.replace(tmp, archive / DB_COPY)


# ====================================================================== sync


def sync(
    lib: Library,
    drive: ConnectedDrive,
    *,
    other_drives: list[ConnectedDrive] | None = None,
    should_stop: Callable[[], bool] | None = None,
    progress: Progress | None = None,
    offload: bool = True,
) -> SyncResult:
    """Bring ``drive`` up to date with the library. Raises NotEnoughSpace before writing anything."""
    conn, archive, tid = lib.conn, drive.archive, drive.target.id
    result = SyncResult()
    stop = should_stop or (lambda: False)

    items = conn.execute(
        "SELECT id, rel_path, size, sha1, on_laptop FROM items WHERE deleted_at IS NULL ORDER BY taken_at, id"
    ).fetchall()
    recorded = {r[0]: r[1] for r in conn.execute(
        "SELECT item_id, sha1 FROM backup_files WHERE target_id = ? AND verified_at IS NOT NULL", (tid,))}
    on_drive, partial = _walk(archive / LIBRARY_DIR, LIBRARY_DIR)
    on_laptop, _ = _walk(lib.library_dir, LIBRARY_DIR)
    item_keys = {rel.casefold() for _i, rel, *_ in items}

    to_copy: list[tuple[int, str, int, str, Path]] = []   # item id, rel, size, sha1, source
    to_adopt: list[tuple[int, str, int, str, bool]] = []  # ... , on_laptop
    to_remove: list[str] = []
    for item_id, rel, size, sha1, laptop in items:
        here = on_drive.get(rel.casefold())
        if here and here[1] == size and recorded.get(item_id) == sha1:
            continue
        if here and here[1] == size:
            to_adopt.append((item_id, here[0], size, sha1, bool(laptop)))
            continue
        if here:  # something else under this name
            if not laptop and not _source_elsewhere(rel, size, other_drives):
                result.failed.append(f"{rel}: the drive copy is wrong and the video is not on the laptop")
                continue
            to_remove.append(here[0])
        src = lib.root / rel if laptop else _source_elsewhere(rel, size, other_drives)
        if src is None:
            result.unavailable.append(f"{rel}: on the other backup drive only; connect it too to copy it here")
            continue
        to_copy.append((item_id, rel, size, sha1, src))

    extras = []
    for key, (rel, size) in on_laptop.items():
        if key in item_keys:
            continue
        here = on_drive.get(key)
        if here and here[1] == size:
            continue
        if here:
            to_remove.append(here[0])
        extras.append((rel, size))
    keep = item_keys | set(on_laptop)
    to_remove += [rel for key, (rel, _s) in on_drive.items() if key not in keep]

    needed = sum(c[2] for c in to_copy) + sum(e[1] for e in extras)
    needed += sum(a[2] for a in to_adopt if a[4])  # in case an existing copy turns out to be wrong
    db_size = (lib.root / APP_DIR / DB_COPY).stat().st_size
    old_db = archive / DB_COPY
    needed += max(0, db_size - (old_db.stat().st_size if old_db.exists() else 0))
    free = free_space(archive)
    if needed > free:
        raise NotEnoughSpace(needed, free)

    for p in partial:
        p.unlink()  # our own unfinished copies from an interrupted sync
    for rel in to_remove:
        _to_removed(archive, rel)
        result.removed += 1

    total = len(to_adopt) + len(to_copy) + len(extras)
    done = 0

    def tick(name: str) -> None:
        nonlocal done
        done += 1
        if progress:
            progress(done, total, name)

    pending = 0

    def maybe_commit() -> None:
        nonlocal pending
        pending += 1
        if pending >= _COMMIT_EVERY:
            conn.commit()
            pending = 0

    for item_id, rel, size, sha1, laptop in to_adopt:
        if stop():
            result.stopped = True
            break
        if sha1_file(fileops.long_path(archive / rel)) == sha1:
            _record(conn, tid, item_id, sha1)
            result.adopted += 1
        else:
            src = lib.root / rel if laptop else _source_elsewhere(rel, size, other_drives)
            if src is None:
                result.failed.append(f"{rel}: the drive copy is damaged and the video is not on the laptop")
            else:
                _to_removed(archive, rel)
                result.removed += 1
                to_copy.append((item_id, rel, size, sha1, src))
                total += 1
        maybe_commit()
        tick(rel)

    if not result.stopped:
        for item_id, rel, size, sha1, src in to_copy:
            if stop():
                result.stopped = True
                break
            try:
                _copy_verified(src, archive / rel, size, sha1)
            except (BackupError, OSError) as exc:
                result.failed.append(f"{rel}: {exc}")
            else:
                _record(conn, tid, item_id, sha1)
                result.copied += 1
                result.bytes_copied += size
            maybe_commit()
            tick(rel)

    if not result.stopped:
        for rel, size in extras:
            if stop():
                result.stopped = True
                break
            try:
                _copy_verified(lib.root / rel, archive / rel, size, sha1_file(fileops.long_path(lib.root / rel)))
                result.extras += 1
                result.bytes_copied += size
            except (BackupError, OSError) as exc:
                result.failed.append(f"{rel}: {exc}")
            tick(rel)

    # Forget records of items the library no longer has (their copies are in _Removed now).
    conn.execute(
        "DELETE FROM backup_files WHERE target_id = ? AND item_id NOT IN (SELECT id FROM items WHERE deleted_at IS NULL)",
        (tid,),
    )
    conn.commit()
    if result.stopped:
        return result
    if offload:
        result.offloaded = offload_videos(lib).offloaded
    conn.execute("UPDATE backup_targets SET last_sync_at = ? WHERE id = ?", (now_iso(), tid))
    conn.commit()
    copy_database(lib, archive)
    if progress and total == 0:
        progress(0, 0, "")
    return result


def _source_elsewhere(rel: str, size: int, others: list[ConnectedDrive] | None) -> Path | None:
    for d in others or []:
        p = d.archive / rel
        lp = fileops.long_path(p)
        if lp.is_file() and lp.stat().st_size == size:
            return p
    return None


# ====================================================================== verify


def verify(
    lib: Library,
    drive: ConnectedDrive,
    *,
    should_stop: Callable[[], bool] | None = None,
    progress: Progress | None = None,
) -> VerifyResult:
    """Re-hash every recorded copy on the drive. Bad or missing copies lose their record."""
    conn, tid = lib.conn, drive.target.id
    rows = conn.execute(
        "SELECT bf.item_id, i.rel_path, bf.sha1 FROM backup_files bf JOIN items i ON i.id = bf.item_id "
        "WHERE bf.target_id = ? ORDER BY i.rel_path", (tid,)
    ).fetchall()
    res = VerifyResult()
    for n, (item_id, rel, sha1) in enumerate(rows, 1):
        if should_stop and should_stop():
            res.stopped = True
            break
        p = fileops.long_path(drive.archive / rel)
        if not p.is_file():
            res.missing.append(rel)
            conn.execute("DELETE FROM backup_files WHERE target_id = ? AND item_id = ?", (tid, item_id))
        elif sha1_file(p) != sha1:
            res.damaged.append(rel)
            conn.execute("DELETE FROM backup_files WHERE target_id = ? AND item_id = ?", (tid, item_id))
        else:
            res.ok += 1
            conn.execute("UPDATE backup_files SET verified_at = ? WHERE target_id = ? AND item_id = ?",
                         (now_iso(), tid, item_id))
        if n % _COMMIT_EVERY == 0:
            conn.commit()
        if progress:
            progress(n, len(rows), rel)
    conn.commit()
    return res


# ====================================================================== video offload


def offload_candidates(conn: sqlite3.Connection) -> list[int]:
    """Videos still on the laptop whose SHA-1 is verified on two backup drives."""
    return [r[0] for r in conn.execute(
        """SELECT i.id FROM items i
           WHERE i.kind = 'video' AND i.on_laptop = 1 AND i.deleted_at IS NULL
             AND (SELECT COUNT(DISTINCT bf.target_id) FROM backup_files bf
                  WHERE bf.item_id = i.id AND bf.sha1 = i.sha1 AND bf.verified_at IS NOT NULL) >= ?
           ORDER BY i.id""",
        (MAX_TARGETS,),
    )]


def offload_videos(lib: Library) -> OffloadResult:
    """Remove verified videos from the laptop, keeping their poster frame in previews\\."""
    res = OffloadResult()
    previews = lib.root / APP_DIR / "previews"
    for item_id in offload_candidates(lib.conn):
        rel, size, sha1 = lib.conn.execute(
            "SELECT rel_path, size, sha1 FROM items WHERE id = ?", (item_id,)).fetchone()
        path = lib.root / rel
        lp = fileops.long_path(path)
        if not lp.is_file():
            res.skipped.append(f"{rel}: not on the laptop")
            continue
        # Only delete exactly what the drives hold.
        if lp.stat().st_size != size or sha1_file(lp) != sha1:
            res.skipped.append(f"{rel}: changed since it was backed up; kept on the laptop")
            continue
        if thumbs.ensure_poster(path, sha1, previews) is None:
            res.no_poster += 1
        lib.conn.execute("UPDATE items SET on_laptop = 0 WHERE id = ?", (item_id,))
        lib.conn.commit()
        lp.unlink()
        fileops.remove_empty_dirs(lp.parent, lib.library_dir)
        res.offloaded += 1
    return res


def locate_on_drives(lib: Library, rel: str, connected: list[ConnectedDrive]) -> Path | None:
    """Where an offloaded file can be read from right now, if anywhere."""
    for d in connected:
        p = d.archive / rel
        if fileops.long_path(p).is_file():
            return p
    return None
