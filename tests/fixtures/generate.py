"""Generate sample media files for tests.

Tests never touch real photos (CLAUDE.md §1.6): everything here is synthesised
into a temp folder. Images carry real EXIF written by Pillow; "RAW" files are
TIFF containers (as ARW/NEF/DNG are), MP4s are minimal ISO-BMFF files with a
real ``mvhd`` box, and a6100 clip sidecars follow Sony's NonRealTimeMeta XML.
"""

from __future__ import annotations

import hashlib
import os
import struct
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

EXIF_IFD = 0x8769
TAG_DATETIME_ORIGINAL = 0x9003
TAG_MAKE = 0x010F
TAG_MODEL = 0x0110

MP4_EPOCH = datetime(1904, 1, 1, tzinfo=timezone.utc)

_IMAGE_FORMATS = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
    ".arw": "TIFF",
    ".cr2": "TIFF",
    ".nef": "TIFF",
    ".dng": "TIFF",
}


def set_mtime(path: Path, when: datetime) -> None:
    ts = when.timestamp()
    os.utime(path, (ts, ts))


def _color_for(path: Path) -> tuple[int, int, int]:
    digest = hashlib.sha1(str(path).encode("utf-8")).digest()
    return digest[0], digest[1], digest[2]


def make_image(
    path: Path | str,
    taken: datetime | None = None,
    *,
    make: str | None = None,
    model: str | None = None,
    size: tuple[int, int] = (16, 12),
    color: tuple[int, int, int] | None = None,
    mtime: datetime | None = None,
) -> Path:
    """Write a small image; EXIF DateTimeOriginal is set when ``taken`` is given.

    Content is derived from the path unless ``color`` is given, so two
    generated images are never accidental byte-for-byte duplicates.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fmt = _IMAGE_FORMATS[path.suffix.lower()]
    img = Image.new("RGB", size, color or _color_for(path))
    kwargs: dict[str, bytes] = {}
    if taken or make or model:
        exif = Image.Exif()
        if make:
            exif[TAG_MAKE] = make
        if model:
            exif[TAG_MODEL] = model
        if taken:
            exif.get_ifd(EXIF_IFD)[TAG_DATETIME_ORIGINAL] = taken.strftime("%Y:%m:%d %H:%M:%S")
        kwargs["exif"] = exif.tobytes()
    img.save(path, fmt, **kwargs)
    if mtime:
        set_mtime(path, mtime)
    return path


def _box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", 8 + len(payload)) + kind + payload


def make_mp4(
    path: Path | str,
    created_utc: datetime | None = None,
    *,
    duration_s: float = 3.0,
    mtime: datetime | None = None,
) -> Path:
    """Write a minimal MP4 (ftyp, mdat, moov/mvhd) with the given creation time.

    ``created_utc=None`` writes a zero creation time, which readers must treat
    as "no date" (common on cameras that only store the date in a sidecar).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    secs = int((created_utc - MP4_EPOCH).total_seconds()) if created_utc else 0
    timescale = 1000
    mvhd = (
        struct.pack(">B3xIIII", 0, secs, secs, timescale, int(duration_s * timescale))
        + struct.pack(">IH10x", 0x00010000, 0x0100)
        + struct.pack(">9I", 0x00010000, 0, 0, 0, 0x00010000, 0, 0, 0, 0x40000000)
        + bytes(24)
        + struct.pack(">I", 2)
    )
    data = (
        _box(b"ftyp", b"isom" + struct.pack(">I", 512) + b"isomiso2mp41")
        # moov after mdat, as most cameras write it
        + _box(b"mdat", hashlib.sha256(str(path).encode("utf-8")).digest() * 8)
        + _box(b"moov", _box(b"mvhd", mvhd))
    )
    path.write_bytes(data)
    if mtime:
        set_mtime(path, mtime)
    return path


def make_sony_clip_xml(
    path: Path | str, created: datetime, *, model: str = "ILCE-6100"
) -> Path:
    """Write an a6100-style ``C0001M01.XML`` sidecar. ``created`` must be tz-aware."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<NonRealTimeMeta xmlns="urn:schemas-professionalDisc:nonRealTimeMeta:ver.2.00" '
        'lastUpdate="2019-10-27T19:00:00+05:30">\n'
        '\t<Duration value="300"/>\n'
        f'\t<CreationDate value="{created.isoformat()}"/>\n'
        f'\t<Device manufacturer="Sony" modelName="{model}" serialNo="0000000"/>\n'
        "</NonRealTimeMeta>\n",
        encoding="utf-8",
    )
    return path


def make_file(path: Path | str, content: bytes = b"junk") -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path
