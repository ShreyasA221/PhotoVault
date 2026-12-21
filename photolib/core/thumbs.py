"""Grid thumbnails and video poster frames (a rebuildable cache under .photoapp)."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

from photolib.core.fileops import long_path

log = logging.getLogger(__name__)

THUMB_SIZE = 320
_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:  # pragma: no cover
    pass


def find_ffmpeg() -> Path | None:
    if getattr(sys, "frozen", False):
        app_dir = Path(sys.executable).resolve().parent
        candidates = [app_dir / "_app" / "ffmpeg.exe", app_dir / "ffmpeg.exe"]
    else:
        candidates = [Path(__file__).resolve().parents[2] / "vendor" / "ffmpeg.exe"]
    for c in candidates:
        if c.exists():
            return c
    found = shutil.which("ffmpeg")
    return Path(found) if found else None


def load_image(path: Path, max_size: tuple[int, int] | None = None) -> Image.Image:
    """Open any supported photo (incl. HEIC, TIFF-based RAW), upright, RGB, optionally shrunk."""
    with Image.open(long_path(path)) as im:
        if max_size:
            im.draft("RGB", max_size)  # fast JPEG downscale while decoding
        img = ImageOps.exif_transpose(im)
        img = img.convert("RGB")
    if max_size:
        img.thumbnail(max_size, Image.Resampling.LANCZOS)
    return img


def _video_poster(src: Path, dst: Path) -> bool:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False
    for seek in ("1", "0"):  # one frame at 1 s; very short clips: the first frame
        cmd = [str(ffmpeg), "-v", "error", "-y", "-ss", seek, "-i", str(long_path(src)),
               "-frames:v", "1", "-q:v", "3", str(dst)]
        try:
            subprocess.run(cmd, check=True, timeout=60, capture_output=True, creationflags=_CREATE_NO_WINDOW)
        except (subprocess.SubprocessError, OSError) as exc:
            log.debug("ffmpeg failed for %s: %s", src, exc)
            continue
        if dst.exists() and dst.stat().st_size > 0:
            return True
    return False


def poster_path(previews_dir: Path, sha1: str) -> Path:
    return previews_dir / sha1[:2] / f"{sha1}.jpg"


def thumb_path(cache_dir: Path, sha1: str, size: int = THUMB_SIZE) -> Path:
    return cache_dir / sha1[:2] / f"{sha1}_{size}.jpg"


def ensure_poster(src: Path, sha1: str, previews_dir: Path) -> Path | None:
    out = poster_path(previews_dir, sha1)
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    return out if _video_poster(src, out) else None


def ensure_thumbnail(
    src: Path,
    sha1: str,
    kind: str,
    cache_dir: Path,
    *,
    size: int = THUMB_SIZE,
    previews_dir: Path | None = None,
) -> Path | None:
    """Path of a cached JPEG thumbnail, rendering it if needed; None if it can't be made."""
    out = thumb_path(cache_dir, sha1, size)
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        if kind == "video":
            # Poster frames live in previews/
            poster = ensure_poster(src, sha1, previews_dir or cache_dir.parent / "previews")
            if not poster:
                return None
            img = load_image(poster, (size, size))
        else:
            img = load_image(src, (size, size))
        # write-then-rename so a half-written file is never served from the cache
        fd, tmp = tempfile.mkstemp(suffix=".jpg", dir=out.parent)
        os.close(fd)
        try:
            img.save(tmp, "JPEG", quality=85)
            os.replace(tmp, out)  # cache file of our own; replacing it is fine
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return out
    except Exception as exc:
        log.debug("no thumbnail for %s: %s", src, exc)
        return None
