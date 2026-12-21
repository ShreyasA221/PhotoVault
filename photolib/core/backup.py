"""Backup drives (CLAUDE.md §7).

A drive holds the same tree as the laptop: ``<drive>\\PhotosLibrary\\<library>\\`` with
``Photos\\`` (a full copy), ``.photoapp\\`` (the database copy and thumbnails, so the drive can be
browsed), ``Removed\\`` and ``.backup\\`` (the drive ID, earlier database copies). The program
itself is copied next to the libraries, so the drive opens on any PC, view only.

Drives are recognised by the ID in ``.backup\\drive-id`` (a UUID), never by drive letter. A sync
copies what is missing, verifies every copy's SHA-1 and records it in ``backup_files``; nothing on
a drive is ever deleted - anything the library no longer has moves to ``Removed\\``.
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

from photolib.core import fileops
from photolib.core.config import APP_DIR, BACKUP_MARK, DB_NAME, LIBRARY_DIR
from photolib.core.db import Library, now_iso
from photolib.core.hashing import sha1_file
from photolib.core.lock import LibraryBusy, LibraryLock

COLLECTION_DIR = "PhotosLibrary"  # used when the library's own folder has no parent name
ID_FILE = f"{BACKUP_MARK}/drive-id"
REMOVED_DIR = "Removed"
DB_COPY = f"{APP_DIR}/{DB_NAME}"
PARTIAL_SUFFIX = ".photoapp-partial"
DB_HISTORY_DIR = f"{BACKUP_MARK}/DatabaseHistory"  # earlier copies of library.db on the drive
DB_HISTORY_KEEP = 10
REMOVED_LOG = "removed-log.txt"  # in Removed\: one line per file moved there
CACHE_DIRS = ("thumbs", "previews")  # under .photoapp: copied so the drive browses quickly
PROGRAM_FILES = ("PhotosLibrary.exe", "photolib.exe")
PROGRAM_DIR = "_app"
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
    archive: Path  # <drive>\PhotosLibrary\<library>


@dataclass
class SyncResult:
    copied: int = 0
    adopted: int = 0       # already on the drive; hashed and recorded
    removed: int = 0       # moved to Removed
    extras: int = 0        # non-item files (camera sidecars) copied
    bytes_copied: int = 0
    stopped: bool = False
    failed: list[str] = field(default_factory=list)


@dataclass
class VerifyResult:
    ok: int = 0
    missing: list[str] = field(default_factory=list)
    damaged: list[str] = field(default_factory=list)
    stopped: bool = False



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


def archive_for(location: Path, library_root: Path) -> Path:
    """Where this library's copy goes on a drive: the same ``<collection>\\<library>`` folders
    as on the laptop. ``location`` may be the drive, its collection folder or the library's folder."""
    location = Path(location).resolve()
    root = Path(library_root).resolve()
    name, collection = root.name, root.parent.name or COLLECTION_DIR
    if location.name.casefold() == name.casefold() and location.parent.name.casefold() == collection.casefold():
        return location
    if location.name.casefold() == collection.casefold():
        return location / name
    return location / collection / name


def _tail(archive: Path) -> str:
    """The archive path without its drive, so a drive found under another letter still matches."""
    return archive.relative_to(archive.anchor).as_posix()


def add_target(lib: Library, location: Path, label: str | None = None) -> Target:
    """Make ``location`` (a drive root or folder) a backup target; returns the known target if it is one."""
    lib.require_writable("adding a backup drive")
    root = lib.root.resolve()
    archive = archive_for(location, root)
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
        (archive / BACKUP_MARK).mkdir(parents=True, exist_ok=True)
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


def known_tails(conn: sqlite3.Connection, library_root: Path | None = None) -> list[str]:
    """Folders (without a drive) to look in: the remembered ones, then the standard
    ``<collection>/<library>`` place, so a copy moved to the drive's top level is found too."""
    tails = sorted(r[0] for r in conn.execute("SELECT value FROM settings WHERE key LIKE 'backup_tail:%'"))
    if library_root is not None:
        root = Path(library_root).resolve()
        standard = f"{root.parent.name or COLLECTION_DIR}/{root.name}"
        if standard not in tails:
            tails.append(standard)
    return tails


def probe(targets: list[Target], tails: list[str], roots: list[Path] | None = None) -> list[ConnectedDrive]:
    """Which targets are plugged in. Touches only the drives, so it can run on any thread."""
    if not targets:
        return []
    by_id = {t.uuid: t for t in targets}
    found: dict[int, ConnectedDrive] = {}
    for root in roots if roots is not None else candidate_roots():
        for archive in (root / t for t in tails):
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
    return probe(list_targets(lib.conn), known_tails(lib.conn, lib.root), roots)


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
    """Move a drive file into Removed\\ (same drive, never overwrites)."""
    src = fileops.long_path(archive / rel)
    dst = _free_name(archive / REMOVED_DIR / rel)
    ldst = fileops.long_path(dst)
    ldst.parent.mkdir(parents=True, exist_ok=True)
    os.rename(src, ldst)
    # Rule 3: moves are logged. These stay on the drive, so the log lives there too.
    log = fileops.long_path(archive / REMOVED_DIR / REMOVED_LOG)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(f"{now_iso()}\t{rel}\t->\t{dst.relative_to(archive).as_posix()}\n")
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


def _integrity_problems(db: Path) -> list[str]:
    """What ``PRAGMA integrity_check`` finds wrong with a database file ([] = healthy)."""
    conn = sqlite3.connect(db)
    try:
        rows = [str(r[0]) for r in conn.execute("PRAGMA integrity_check")]
    finally:
        conn.close()
    return [] if rows == ["ok"] else rows


def _fold_in_wal(db: Path) -> None:
    """The drive's database may have been opened (browsing the drive): fold any leftover
    -wal file into it, so it can never be replayed onto the copy that replaces it."""
    if Path(str(db) + "-wal").exists() or Path(str(db) + "-shm").exists():
        conn = sqlite3.connect(db)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.execute("PRAGMA journal_mode=DELETE")
        finally:
            conn.close()
    for suffix in ("-wal", "-shm"):
        side = Path(str(db) + suffix)
        if side.exists():
            side.unlink()  # empty after the checkpoint; SQLite's own working file


def copy_database(lib: Library, archive: Path) -> None:
    """Put a consistent, checked copy of library.db on the drive.

    The copy is checked with ``PRAGMA integrity_check`` before it replaces anything, so a
    damaged laptop database never overwrites a good one on the drive. The previous copy is
    kept in ``.backup\\DatabaseHistory\\`` (the newest DB_HISTORY_KEEP of them).
    """
    current = archive / DB_COPY
    current.parent.mkdir(parents=True, exist_ok=True)
    tmp = current.with_name(current.name + PARTIAL_SUFFIX)
    if tmp.exists():
        tmp.unlink()  # our own unfinished copy
    dest = sqlite3.connect(tmp)
    try:
        lib.conn.commit()
        lib.conn.backup(dest)
        dest.execute("PRAGMA journal_mode=DELETE")  # one self-contained file on the drive
    finally:
        dest.close()
    problems = _integrity_problems(tmp)
    if problems:
        tmp.unlink()
        raise BackupError("The library database failed its integrity check, so it was not copied to the "
                          "drive; the drive keeps its previous copy. " + "; ".join(problems[:3]))
    if current.exists():
        _fold_in_wal(current)
        history = archive / DB_HISTORY_DIR
        history.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        os.replace(current, _free_name(history / f"library-{stamp}.db"))
        old = sorted(history.glob("library-*.db"))
        for p in old[:-DB_HISTORY_KEEP]:
            p.unlink()  # our own database copies, oldest first
    os.replace(tmp, current)


def _copy_cache(lib: Library, archive: Path) -> None:
    """Thumbnails and video posters, so browsing the drive is quick. A cache: copied when
    missing, never verified; a failure here never fails the sync."""
    for name in CACHE_DIRS:
        top = lib.root / APP_DIR / name
        if not top.is_dir():
            continue
        for dirpath, _dirs, files in os.walk(top):
            for f in files:
                src = Path(dirpath) / f
                dst = archive / APP_DIR / name / src.relative_to(top)
                if dst.exists() or f.endswith(PARTIAL_SUFFIX):
                    continue
                try:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    tmp = dst.with_name(dst.name + PARTIAL_SUFFIX)
                    shutil.copy2(src, tmp)
                    os.replace(tmp, dst)
                except OSError:
                    continue


def program_dir() -> Path | None:
    """The folder of the installed program (PhotosLibrary.exe), when running the built app."""
    import sys

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return None


def copy_program(source: Path, collection: Path) -> list[str]:
    """Copy the program (PhotosLibrary.exe, photolib.exe, _app\\) next to the libraries on the
    drive, so the drive can be opened on any PC. Files already there with the same size and
    time are skipped. Returns problems (a failure here never fails the sync)."""
    problems: list[str] = []
    pairs: list[tuple[Path, Path]] = []
    for name in PROGRAM_FILES:
        if (source / name).is_file():
            pairs.append((source / name, collection / name))
    if (source / PROGRAM_DIR).is_dir():
        for dirpath, _dirs, files in os.walk(source / PROGRAM_DIR):
            for f in files:
                src = Path(dirpath) / f
                pairs.append((src, collection / src.relative_to(source)))
    for src, dst in pairs:
        try:
            st = src.stat()
            if dst.exists():
                dt = dst.stat()
                if dt.st_size == st.st_size and int(dt.st_mtime) == int(st.st_mtime):
                    continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + PARTIAL_SUFFIX)
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
        except OSError as exc:  # e.g. the drive's copy of the app is running
            problems.append(f"program file {dst.name}: {exc}")
    return problems


# ====================================================================== sync


def sync(
    lib: Library,
    drive: ConnectedDrive,
    *,
    should_stop: Callable[[], bool] | None = None,
    progress: Progress | None = None,
) -> SyncResult:
    """Bring ``drive`` up to date with the library. Raises NotEnoughSpace before writing anything,
    and BackupError if the drive's copy of the library is open (browsed from the drive)."""
    lib.require_writable("syncing")
    try:
        drive_lock = LibraryLock(drive.archive).acquire()
    except LibraryBusy:
        raise BackupError("The copy of this library on the drive is open in a window (browsing the drive). "
                          "Close it, then sync.") from None
    try:
        return _sync(lib, drive, should_stop=should_stop, progress=progress)
    finally:
        drive_lock.release()


def _sync(
    lib: Library,
    drive: ConnectedDrive,
    *,
    should_stop: Callable[[], bool] | None = None,
    progress: Progress | None = None,
) -> SyncResult:
    conn, archive, tid = lib.conn, drive.archive, drive.target.id
    result = SyncResult()
    stop = should_stop or (lambda: False)

    items = conn.execute(
        "SELECT id, rel_path, size, sha1 FROM items WHERE deleted_at IS NULL ORDER BY taken_at, id"
    ).fetchall()
    recorded = {r[0]: r[1] for r in conn.execute(
        "SELECT item_id, sha1 FROM backup_files WHERE target_id = ? AND verified_at IS NOT NULL", (tid,))}
    on_drive, partial = _walk(archive / LIBRARY_DIR, LIBRARY_DIR)
    on_laptop, _ = _walk(lib.library_dir, LIBRARY_DIR)
    item_keys = {rel.casefold() for _i, rel, *_ in items}

    to_copy: list[tuple[int, str, int, str, Path]] = []   # item id, rel, size, sha1, source
    to_adopt: list[tuple[int, str, int, str]] = []        # already on the drive: hash and record
    to_remove: list[str] = []
    for item_id, rel, size, sha1 in items:
        here = on_drive.get(rel.casefold())
        if here and here[1] == size and recorded.get(item_id) == sha1:
            continue
        src = lib.root / rel
        lsrc = fileops.long_path(src)
        if not lsrc.is_file() or lsrc.stat().st_size != size:
            # The laptop copy is gone or changed: never touch what the drive holds for it.
            result.failed.append(f"{rel}: missing or changed on the laptop; its drive copy is left as it is")
            continue
        if here and here[1] == size:
            to_adopt.append((item_id, here[0], size, sha1))
            continue
        if here:  # something else under this name
            to_remove.append(here[0])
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
    needed += sum(a[2] for a in to_adopt)  # in case an existing copy turns out to be wrong
    # the previous library.db stays in DatabaseHistory, so the new copy needs its full size
    needed += (lib.root / DB_COPY).stat().st_size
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

    for item_id, rel, size, sha1 in to_adopt:
        if stop():
            result.stopped = True
            break
        if sha1_file(fileops.long_path(archive / rel)) == sha1:
            _record(conn, tid, item_id, sha1)
            result.adopted += 1
        else:  # damaged or different: set it aside and copy the laptop's file
            _to_removed(archive, rel)
            result.removed += 1
            to_copy.append((item_id, rel, size, sha1, lib.root / rel))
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

    # Forget records of items the library no longer has (their copies are in Removed now).
    conn.execute(
        "DELETE FROM backup_files WHERE target_id = ? AND item_id NOT IN (SELECT id FROM items WHERE deleted_at IS NULL)",
        (tid,),
    )
    conn.commit()
    if result.stopped:
        return result
    try:
        copy_database(lib, archive)
    except (BackupError, OSError, sqlite3.Error) as exc:
        result.failed.append(f"library.db: {exc}")
        return result  # not marked as synced
    conn.execute("UPDATE backup_targets SET last_sync_at = ? WHERE id = ?", (now_iso(), tid))
    conn.commit()
    _copy_cache(lib, archive)
    program = program_dir()
    if program:
        result.failed += copy_program(program, archive.parent)
    if progress and total == 0:
        progress(0, 0, "")
    return result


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
