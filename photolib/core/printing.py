"""Print queue: pick photos for lab prints, export copies to one folder, remember what was printed.

States per print (``print_items.status``): queued -> exported -> printed. A photo with no row
is "none". Every print is its own row, so reprints keep their own history (CLAUDE.md §13).

Export only ever writes copies; originals are opened read-only. The only files this module
deletes are its own exported copies, listed by name in ``print_items.export_path``.
"""

from __future__ import annotations

import io
import logging
import os
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from PIL import Image, ImageCms, ImageOps

from photolib.core.db import Library, now_iso
from photolib.core.fileops import long_path
from photolib.core.hashing import sha1_file

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:  # pragma: no cover
    pass

log = logging.getLogger(__name__)

DEFAULT_DIR = "Prints"
PARTIAL_SUFFIX = ".photoapp-partial"
LOW_RES = 1200  # long side in pixels; smaller prints look soft
JPEG_QUALITY = 95
RAW_EXTS = {".arw", ".cr2", ".cr3", ".nef", ".dng"}
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
SRGB_ICC = _SRGB.tobytes()


def print_dir(lib: Library) -> Path:
    """Where exports go: the ``print_dir`` setting, default ``<library>\\Prints``."""
    custom = lib.setting("print_dir")
    return Path(custom) if custom else lib.root / DEFAULT_DIR


def format_day(iso: str | None) -> str:
    if not iso:
        return ""
    d = date.fromisoformat(iso[:10])
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year}"


# ------------------------------------------------------------------ queue


@dataclass
class QueueResult:
    added: list[int] = field(default_factory=list)
    removed: list[int] = field(default_factory=list)
    printed_before: dict[int, str] = field(default_factory=dict)  # item id -> last printed day
    videos: list[int] = field(default_factory=list)
    exported: list[int] = field(default_factory=list)  # already copied out, waiting for the lab

    @property
    def question(self) -> str:
        """The "Printed on <date>. Add again?" prompt, or "" when nothing needs asking."""
        if not self.printed_before:
            return ""
        last = max(self.printed_before.values())
        if len(self.printed_before) == 1:
            return f"Printed on {format_day(last)}. Add again?"
        n = len(self.printed_before)
        return f"{n} of these photos were printed before (last on {format_day(last)}). Add them again?"


def _kinds(conn: sqlite3.Connection, ids: list[int]) -> dict[int, str]:
    out: dict[int, str] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        out.update(conn.execute(
            f"SELECT id, kind FROM items WHERE id IN ({','.join('?' * len(chunk))}) AND deleted_at IS NULL",
            chunk).fetchall())
    return out


def state(conn: sqlite3.Connection, item_id: int) -> tuple[str, str | None]:
    """(none | queued | exported | printed, last printed day or None)."""
    active = conn.execute(
        "SELECT status FROM print_items WHERE item_id = ? AND status <> 'printed' ORDER BY id DESC LIMIT 1",
        (item_id,)).fetchone()
    printed = conn.execute(
        "SELECT MAX(printed_at) FROM print_items WHERE item_id = ? AND status = 'printed'", (item_id,)
    ).fetchone()[0]
    if active:
        return active[0], printed
    return ("printed" if printed else "none"), printed


def queue(conn: sqlite3.Connection, item_ids: Iterable[int], *, again: bool = False) -> QueueResult:
    """Add photos to the queue. Videos are refused; printed photos need ``again=True``."""
    ids = list(dict.fromkeys(int(i) for i in item_ids))
    kinds = _kinds(conn, ids)
    result = QueueResult()
    for item_id in ids:
        kind = kinds.get(item_id)
        if kind is None:
            continue
        if kind == "video":
            result.videos.append(item_id)
            continue
        status, printed = state(conn, item_id)
        if status in ("queued", "exported"):
            continue  # already on its way
        if printed and not again:
            result.printed_before[item_id] = printed
            continue
        conn.execute("INSERT INTO print_items(item_id, status, added_at) VALUES (?, 'queued', ?)",
                     (item_id, now_iso()))
        result.added.append(item_id)
    conn.commit()
    return result


def unqueue(conn: sqlite3.Connection, item_ids: Iterable[int]) -> QueueResult:
    """Take photos out of the queue. Exported ones stay: their copy is already in the folder."""
    result = QueueResult()
    for item_id in dict.fromkeys(int(i) for i in item_ids):
        cur = conn.execute("DELETE FROM print_items WHERE item_id = ? AND status = 'queued'", (item_id,))
        if cur.rowcount:
            result.removed.append(item_id)
        elif conn.execute("SELECT 1 FROM print_items WHERE item_id = ? AND status = 'exported'",
                          (item_id,)).fetchone():
            result.exported.append(item_id)
    conn.commit()
    return result


def toggle(conn: sqlite3.Connection, item_ids: Iterable[int], *, again: bool = False) -> QueueResult:
    """The P key: take the photos out if all are already queued, otherwise queue them."""
    ids = list(dict.fromkeys(int(i) for i in item_ids))
    kinds = _kinds(conn, ids)
    photos = [i for i in ids if kinds.get(i) not in (None, "video")]
    if photos and all(state(conn, i)[0] in ("queued", "exported") for i in photos):
        result = unqueue(conn, photos)
    else:
        result = queue(conn, photos, again=again)
    result.videos = [i for i in ids if kinds.get(i) == "video"]
    return result


def queued_count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM print_items WHERE status = 'queued'").fetchone()[0]


def exported_count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM print_items WHERE status = 'exported'").fetchone()[0]


@dataclass(frozen=True)
class PrintEntry:
    print_id: int
    item_id: int
    status: str  # queued | exported
    rel_path: str
    filename: str
    sha1: str
    taken_at: str | None
    long_side: int | None
    added_at: str
    exported_at: str | None

    @property
    def low_res(self) -> bool:
        return self.long_side is not None and self.long_side < LOW_RES


def _pixel_size(path: Path) -> tuple[int, int] | None:
    try:
        with Image.open(long_path(path)) as im:
            return im.size
    except (OSError, ValueError):
        return None


def entries(lib: Library) -> list[PrintEntry]:
    """Photos in the queue or exported and waiting for the lab, oldest pick first."""
    out = []
    rows = lib.conn.execute(
        """SELECT p.id, p.item_id, p.status, i.rel_path, i.filename, i.sha1, i.taken_at, i.width, i.height,
                  p.added_at, p.exported_at
           FROM print_items p JOIN items i ON i.id = p.item_id
           WHERE p.status IN ('queued', 'exported') ORDER BY p.status DESC, p.id""").fetchall()
    for pid, iid, status, rel, name, sha1, taken, w, h, added, exported in rows:
        if not (w and h):
            size = _pixel_size(lib.root / rel)
            if size:
                w, h = size
                lib.conn.execute("UPDATE items SET width = ?, height = ? WHERE id = ?", (w, h, iid))
        long_side = max(w, h) if w and h else None
        out.append(PrintEntry(pid, iid, status, rel, name, sha1, taken, long_side, added, exported))
    lib.conn.commit()
    return out


# ------------------------------------------------------------------ export


def _raw_preview(path: Path) -> Image.Image | None:
    """The largest JPEG embedded in a RAW file (the camera's full-size preview), upright."""
    data = long_path(path).read_bytes()
    best: tuple[int, int] | None = None  # (area, offset)
    pos, tried = 0, 0
    while tried < 40:
        pos = data.find(b"\xff\xd8\xff", pos)
        if pos < 0:
            break
        tried += 1
        try:
            with Image.open(io.BytesIO(data[pos:pos + 256 * 1024])) as im:
                if im.format == "JPEG":
                    area = im.size[0] * im.size[1]
                    if best is None or area > best[0]:
                        best = (area, pos)
        except (OSError, ValueError, SyntaxError):
            pass
        pos += 3
    if best is None:
        return None
    preview = Image.open(io.BytesIO(data[best[1]:]))
    preview.load()
    if preview.getexif().get(0x0112, 1) == 1:
        try:  # the preview often has no orientation of its own: use the RAW's
            with Image.open(long_path(path)) as raw:
                orientation = raw.getexif().get(0x0112, 1)
        except (OSError, ValueError, SyntaxError):
            orientation = 1
        if orientation != 1:
            exif = preview.getexif()
            exif[0x0112] = orientation
            preview.info["exif"] = exif.tobytes()
    return preview


def _open_source(path: Path, kind: str) -> Image.Image:
    if kind == "raw" or path.suffix.lower() in RAW_EXTS:
        preview = _raw_preview(path)
        if preview is not None:
            with Image.open(long_path(path)) as im:
                own = im.size[0] * im.size[1]
            if preview.size[0] * preview.size[1] >= own:
                return preview
    img = Image.open(long_path(path))
    img.load()
    return img


def _to_srgb(img: Image.Image, icc: bytes | None) -> Image.Image:
    if img.mode not in ("RGB", "CMYK", "L"):
        if img.mode in ("RGBA", "LA", "P", "PA"):
            img = img.convert("RGBA")
            white = Image.new("RGB", img.size, (255, 255, 255))
            white.paste(img, mask=img.getchannel("A"))
            img = white
        else:
            img = img.convert("RGB")
    if icc:
        try:
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            if "srgb" not in (ImageCms.getProfileDescription(src) or "").lower():
                return ImageCms.profileToProfile(
                    img, src, _SRGB, renderingIntent=ImageCms.Intent.PERCEPTUAL, outputMode="RGB")
        except (ImageCms.PyCMSError, OSError, ValueError) as exc:
            log.info("colour profile not usable, treating as sRGB: %s", exc)
    return img.convert("RGB")


def render_print(path: Path, kind: str = "photo") -> Image.Image:
    """The pixels the lab gets: upright, sRGB, full size, no cropping."""
    img = _open_source(path, kind)
    icc = img.info.get("icc_profile")
    upright = ImageOps.exif_transpose(img)
    return _to_srgb(upright, icc)


def _free_name(dest: Path, stem: str) -> str:
    n = 1
    while True:
        name = f"{stem}.jpg" if n == 1 else f"{stem}_{n}.jpg"
        if not long_path(dest / name).exists() and not long_path(dest / (name + PARTIAL_SUFFIX)).exists():
            return name
        n += 1


def _write_jpeg(img: Image.Image, target: Path) -> None:
    """Write via a partial file, check it reads back at the right size, then give it its name."""
    partial = long_path(target.with_name(target.name + PARTIAL_SUFFIX))
    try:
        with open(partial, "wb") as f:
            img.save(f, "JPEG", quality=JPEG_QUALITY, subsampling=0, icc_profile=SRGB_ICC)
            f.flush()
            os.fsync(f.fileno())
        with Image.open(partial) as check:
            if check.size != img.size:
                raise OSError(f"written copy reads back as {check.size}, expected {img.size}")
            check.verify()
        os.rename(partial, long_path(target))  # never replaces: the name was checked free
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


@dataclass
class ExportResult:
    dest: Path
    exported: int = 0
    failed: list[str] = field(default_factory=list)
    stopped: bool = False


def export(
    lib: Library,
    dest: Path | None = None,
    *,
    progress: Callable[[int, int, str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> ExportResult:
    """Copy every queued photo to the print folder as a print-ready JPEG; mark them exported."""
    lib.require_writable("exporting prints")
    dest = Path(dest) if dest else print_dir(lib)
    result = ExportResult(dest)
    conn = lib.conn
    rows = conn.execute(
        """SELECT p.id, i.rel_path, i.filename, i.kind FROM print_items p
           JOIN items i ON i.id = p.item_id WHERE p.status = 'queued' ORDER BY p.id""").fetchall()
    if not rows:
        return result
    long_path(dest).mkdir(parents=True, exist_ok=True)
    for n, (pid, rel, filename, kind) in enumerate(rows):
        if should_stop and should_stop():
            result.stopped = True
            break
        if progress:
            progress(n, len(rows), filename)
        src = lib.root / rel
        if not long_path(src).is_file():
            result.failed.append(f"{filename}: the original is missing from the library folder")
            continue
        try:
            img = render_print(src, kind)
            name = _free_name(dest, Path(filename).stem)
            _write_jpeg(img, dest / name)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
            result.failed.append(f"{filename}: {exc}")
            continue
        conn.execute("UPDATE print_items SET status = 'exported', exported_at = ?, export_path = ?, "
                     "export_sha1 = ? WHERE id = ?", (now_iso(), name, sha1_file(long_path(dest / name)), pid))
        conn.commit()
        result.exported += 1
    if progress and not result.stopped:
        progress(len(rows), len(rows), "")
    return result


# ------------------------------------------------------------------ after the lab


def mark_printed(conn: sqlite3.Connection, today: date | None = None) -> int:
    """Every exported photo becomes printed, with ``printed_at`` = today."""
    day = (today or date.today()).isoformat()
    cur = conn.execute("UPDATE print_items SET status = 'printed', printed_at = ? WHERE status = 'exported'",
                       (day,))
    conn.commit()
    return cur.rowcount


def copies_to_clear(lib: Library, dest: Path | None = None) -> list[Path]:
    """Our own copies of printed photos still in the print folder, byte for byte as we wrote them.

    A file you edited, or replaced with another under the same name, is not ours any more
    and is left alone.
    """
    dest = Path(dest) if dest else print_dir(lib)
    out = []
    for name, sha1 in lib.conn.execute(
            "SELECT export_path, export_sha1 FROM print_items WHERE status = 'printed' AND export_path IS NOT NULL"):
        if not name or Path(name).name != name or not sha1:
            continue  # only plain names inside the folder, with a known content
        p = dest / name
        if long_path(p).is_file() and sha1_file(long_path(p)) == sha1:
            out.append(p)
    return out


def clear_copies(lib: Library, dest: Path | None = None) -> tuple[int, int]:
    """Delete the exported copies of printed photos (copies only, never originals).

    Returns (removed, files left in the folder). Other files in the folder are not touched.
    """
    lib.require_writable("clearing prints")
    dest = Path(dest) if dest else print_dir(lib)
    removed = 0
    for p in copies_to_clear(lib, dest):
        try:
            long_path(p).unlink()
            removed += 1
        except OSError as exc:
            log.warning("could not remove %s: %s", p, exc)
            continue
        lib.conn.execute("UPDATE print_items SET export_path = NULL WHERE status = 'printed' AND export_path = ?",
                         (p.name,))
    lib.conn.commit()
    left = sum(1 for _ in long_path(dest).iterdir()) if long_path(dest).is_dir() else 0
    return removed, left
