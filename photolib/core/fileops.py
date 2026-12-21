"""Safe file moves (CLAUDE.md §1): never overwrite, verify every move.

Same volume: ``os.replace`` after checking the target is free.
Across volumes: copy, verify size + SHA-1, then delete the source.
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
from pathlib import Path

from photolib.core.hashing import sha1_file

_IS_WINDOWS = sys.platform == "win32"


class MoveError(Exception):
    pass


def long_path(path: Path | str) -> Path:
    r"""Return an absolute path that works past MAX_PATH on Windows (``\\?\`` form)."""
    p = str(path)
    if not _IS_WINDOWS or p.startswith("\\\\?\\"):
        return Path(p)
    p = os.path.abspath(p)
    if p.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + p[2:])
    return Path("\\\\?\\" + p)


def plain_path(path: Path | str) -> Path:
    r"""Strip a ``\\?\`` prefix again, for display and storage."""
    p = str(path)
    if p.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + p[8:])
    if p.startswith("\\\\?\\"):
        return Path(p[4:])
    return Path(p)


def same_volume(src: Path, dst_dir: Path) -> bool:
    return os.stat(long_path(src)).st_dev == os.stat(long_path(dst_dir)).st_dev


def copy_file(src: Path, dst: Path) -> None:
    shutil.copy2(long_path(src), long_path(dst))


def move_file(src: Path, dst: Path, expected_size: int, expected_sha1: str | None = None) -> None:
    """Move ``src`` to ``dst``; never overwrites; raises MoveError on any problem.

    On failure the source is left in place (a partial cross-volume copy is removed).
    """
    lsrc, ldst = long_path(src), long_path(dst)
    if not lsrc.is_file():
        raise MoveError(f"source missing: {src}")
    if lsrc.stat().st_size != expected_size:
        raise MoveError(f"source changed size since scanning: {src}")
    if ldst.exists():
        raise MoveError(f"target already exists, not overwriting: {dst}")
    ldst.parent.mkdir(parents=True, exist_ok=True)

    if same_volume(lsrc, ldst.parent):
        os.replace(lsrc, ldst)
        if not ldst.is_file() or ldst.stat().st_size != expected_size:
            raise MoveError(f"size check failed after move: {dst}")
        return

    try:
        copy_file(lsrc, ldst)
        if ldst.stat().st_size != expected_size:
            raise MoveError(f"size check failed after copy: {dst}")
        digest = sha1_file(ldst)
        if digest != (expected_sha1 or sha1_file(lsrc)):
            raise MoveError(f"SHA-1 check failed after copy: {dst}")
        # Inside the try: if the source cannot be removed (locked, read-only), the verified
        # copy is taken away again, so a file is never left in two places untracked.
        lsrc.unlink()
    except BaseException:
        # Only ever removes our own copy, and only while the source is still there.
        # copy2 copies the read-only flag too (files from cards and CDs often have it),
        # so clear it on our copy first. The user's source keeps its flag.
        if ldst.exists() and lsrc.exists():
            os.chmod(ldst, stat.S_IWRITE | stat.S_IREAD)
            ldst.unlink()
        raise


def clear_read_only(path: Path | str) -> None:
    """Drop the read-only flag (files from cards and CDs often carry it). Content is untouched."""
    lp = long_path(path)
    mode = lp.stat().st_mode
    if not mode & stat.S_IWRITE:
        os.chmod(lp, mode | stat.S_IWRITE)


def is_copy_of(candidate: Path | str, original: Path | str) -> bool:
    """True if ``candidate`` holds the same bytes as ``original``, or the start of them
    (an unfinished copy). Used before removing a file we believe we wrote."""
    lc, lo = long_path(candidate), long_path(original)
    if lc.stat().st_size > lo.stat().st_size:
        return False
    with open(lc, "rb") as fc, open(lo, "rb") as fo:
        while True:
            a = fc.read(1 << 20)
            if not a:
                return True
            if fo.read(len(a)) != a:
                return False


def remove_empty_dirs(start: Path, stop: Path) -> None:
    """rmdir ``start`` and its parents while they are empty, never ``stop`` or above."""
    cur, lstop = long_path(start), long_path(stop)
    while cur != lstop and lstop in cur.parents:
        try:
            cur.rmdir()
        except OSError:
            return
        cur = cur.parent
