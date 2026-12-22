"""Read capture dates and basic properties from photos and videos.

Two backends:
* ExifTool (``pyexiftool``), used when ``exiftool.exe`` is found in ``vendor/``,
  next to the app, or on PATH. Covers every format including HEIC, CR3, MTS.
* Built-in readers, used otherwise: Pillow for images and TIFF-based RAW,
  an ISO-BMFF ``mvhd`` reader for MP4/MOV/3GP, and the a6100 clip XML sidecar.
"""

from __future__ import annotations

import logging
import shutil
import struct
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

from photolib.core.config import ImportConfig
from photolib.core.dates import parse_exif_datetime
from photolib.core.fileops import long_path

log = logging.getLogger(__name__)

MP4_EPOCH = datetime(1904, 1, 1, tzinfo=timezone.utc)
_EXIF_IFD = 0x8769
_TAG_DTO = 0x9003
_TAG_DT_DIGITIZED = 0x9004
_TAG_MAKE = 0x010F
_TAG_MODEL = 0x0110
_BMFF_EXTS = {".mp4", ".mov", ".3gp", ".m4v"}

# (path, kind, sidecar or None)
MetaRequest = tuple[Path, str, Path | None]


@dataclass(frozen=True)
class Meta:
    taken_at: datetime | None = None  # naive local wall-clock time
    taken_source: str | None = None  # exif | video | xml
    make: str | None = None
    camera: str | None = None
    width: int | None = None
    height: int | None = None
    duration: float | None = None


def _camera(make: str | None, model: str | None) -> str | None:
    make, model = (make or "").strip(), (model or "").strip()
    if make and model.lower().startswith(make.lower()):
        return model
    return " ".join(p for p in (make, model) if p) or None


def _to_local(utc: datetime, tz: tzinfo | None) -> datetime:
    return utc.astimezone(tz).replace(tzinfo=None)


# ------------------------------------------------------------ built-in readers


def _read_image(path: Path) -> Meta:
    from PIL import Image

    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except ImportError:  # pragma: no cover
        pass
    try:
        with Image.open(long_path(path)) as im:
            exif = im.getexif()
            sub = exif.get_ifd(_EXIF_IFD)
            taken = parse_exif_datetime(sub.get(_TAG_DTO)) or parse_exif_datetime(
                sub.get(_TAG_DT_DIGITIZED)
            )
            make = (exif.get(_TAG_MAKE) or "").strip() or None
            return Meta(
                taken_at=taken,
                taken_source="exif" if taken else None,
                make=make,
                camera=_camera(make, exif.get(_TAG_MODEL)),
                width=im.width,
                height=im.height,
            )
    except Exception as exc:  # unreadable / unsupported: fall back to other date sources
        log.debug("no image metadata for %s: %s", path, exc)
        return Meta()


def _iter_boxes(f, end: int):
    while f.tell() + 8 <= end:
        start = f.tell()
        size, kind = struct.unpack(">I4s", f.read(8))
        header = 8
        if size == 1:
            size = struct.unpack(">Q", f.read(8))[0]
            header = 16
        elif size == 0:
            size = end - start
        if size < header:
            return
        yield kind, start + header, start + size
        f.seek(start + size)


def read_mvhd(path: Path) -> tuple[datetime | None, float | None]:
    """(creation time as UTC, duration seconds) from an MP4/MOV ``moov/mvhd`` box."""
    with open(long_path(path), "rb") as f:
        f.seek(0, 2)
        file_end = f.tell()
        f.seek(0)
        for kind, body, end in _iter_boxes(f, file_end):
            if kind != b"moov":
                continue
            f.seek(body)
            for sub, sbody, _ in _iter_boxes(f, end):
                if sub != b"mvhd":
                    continue
                f.seek(sbody)
                version = f.read(4)[0]
                if version == 1:
                    created, _mod, scale, dur = struct.unpack(">QQIQ", f.read(28))
                else:
                    created, _mod, scale, dur = struct.unpack(">IIII", f.read(16))
                when = MP4_EPOCH + timedelta(seconds=created) if created else None
                return when, (dur / scale if scale else None)
    return None, None


def read_sony_xml(path: Path) -> tuple[datetime | None, str | None]:
    """(local wall-clock creation time, camera) from an a6100 ``C0001M01.XML``."""
    try:
        root = ET.parse(long_path(path)).getroot()
    except (ET.ParseError, OSError):
        return None, None
    created = camera = None
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "CreationDate" and el.get("value"):
            try:
                # Keep the camera's own wall-clock time; the offset is its time zone.
                created = datetime.fromisoformat(el.get("value", "")).replace(tzinfo=None)
            except ValueError:
                pass
        elif tag == "Device":
            camera = _camera(el.get("manufacturer"), el.get("modelName"))
    return created, camera


def _read_video(path: Path, sidecar: Path | None, tz: tzinfo | None) -> Meta:
    created = duration = None
    if path.suffix.lower() in _BMFF_EXTS:
        try:
            created, duration = read_mvhd(path)
        except (OSError, struct.error, IndexError) as exc:
            log.debug("no mvhd in %s: %s", path, exc)
    if created:
        return Meta(taken_at=_to_local(created, tz), taken_source="video", duration=duration)
    if sidecar:
        when, camera = read_sony_xml(sidecar)
        if when:
            return Meta(taken_at=when, taken_source="xml", camera=camera, duration=duration)
    return Meta(duration=duration)


def _read_builtin(req: MetaRequest, tz: tzinfo | None) -> Meta:
    path, kind, sidecar = req
    if kind == "video":
        return _read_video(path, sidecar, tz)
    return _read_image(path)


def _read_builtin_star(args: tuple[MetaRequest, tzinfo | None]) -> Meta:
    return _read_builtin(*args)


# ------------------------------------------------------------ ExifTool backend


def find_exiftool(cfg: ImportConfig) -> Path | None:
    if not cfg.use_exiftool:
        return None
    if cfg.exiftool_path:
        return cfg.exiftool_path if cfg.exiftool_path.exists() else None
    if getattr(sys, "frozen", False):  # PyInstaller build: exiftool.exe is in _app\ next to the app
        app_dir = Path(sys.executable).resolve().parent
        candidates = [app_dir / "_app" / "exiftool.exe", app_dir / "exiftool.exe"]
    else:
        candidates = [Path(__file__).resolve().parents[2] / "vendor" / "exiftool.exe"]
    for vendored in candidates:
        if vendored.exists():
            return vendored
    found = shutil.which("exiftool")
    return Path(found) if found else None


def _read_exiftool(requests: list[MetaRequest], exe: Path, tz: tzinfo | None,
                   tick: Callable[[int, int], None] | None = None) -> dict[Path, Meta]:
    import exiftool

    tags = [
        "EXIF:DateTimeOriginal", "EXIF:CreateDate", "QuickTime:CreateDate",
        "EXIF:Make", "EXIF:Model", "QuickTime:Make", "QuickTime:Model",
        "File:ImageWidth", "File:ImageHeight", "Composite:ImageSize",
        "QuickTime:Duration", "QuickTime:ImageWidth", "QuickTime:ImageHeight",
    ]
    out: dict[Path, Meta] = {}
    with exiftool.ExifToolHelper(executable=str(exe), common_args=["-G", "-n"]) as et:
        for i in range(0, len(requests), 50):  # small batches, so progress moves steadily
            if tick:
                tick(i, len(requests))
            chunk = requests[i : i + 50]
            rows = et.get_tags([str(long_path(p)) for p, _, _ in chunk], tags)
            for (path, kind, sidecar), row in zip(chunk, rows):
                make = row.get("EXIF:Make") or row.get("QuickTime:Make")
                make = str(make).strip() if make else None
                camera = _camera(make, row.get("EXIF:Model") or row.get("QuickTime:Model"))
                taken, source = None, None
                if kind == "video":
                    qt = parse_exif_datetime(str(row.get("QuickTime:CreateDate", "")))
                    if qt:  # QuickTime times are UTC
                        taken, source = _to_local(qt.replace(tzinfo=timezone.utc), tz), "video"
                    elif sidecar:
                        taken, xml_camera = read_sony_xml(sidecar)
                        source = "xml" if taken else None
                        camera = camera or xml_camera
                else:
                    taken = parse_exif_datetime(str(row.get("EXIF:DateTimeOriginal", ""))) or (
                        parse_exif_datetime(str(row.get("EXIF:CreateDate", "")))
                    )
                    source = "exif" if taken else None
                width = row.get("File:ImageWidth") or row.get("QuickTime:ImageWidth")
                height = row.get("File:ImageHeight") or row.get("QuickTime:ImageHeight")
                duration = row.get("QuickTime:Duration")
                out[path] = Meta(
                    taken_at=taken,
                    taken_source=source,
                    make=make,
                    camera=camera,
                    width=int(width) if width else None,
                    height=int(height) if height else None,
                    duration=float(duration) if duration else None,
                )
    if tick:
        tick(len(requests), len(requests))
    return out


# ------------------------------------------------------------ entry point


def read_metadata(requests: list[MetaRequest], cfg: ImportConfig,
                  tick: Callable[[int, int], None] | None = None) -> dict[Path, Meta]:
    """Dates, camera and size of every file. ``tick(done, total)`` hears how far it has got."""
    if exe := find_exiftool(cfg):
        return _read_exiftool(requests, exe, cfg.local_tz, tick)
    total = len(requests)
    out: dict[Path, Meta] = {}
    if total < cfg.parallel_threshold:
        for r in requests:
            out[r[0]] = _read_builtin(r, cfg.local_tz)
            if tick:
                tick(len(out), total)
        return out
    with ProcessPoolExecutor(max_workers=cfg.workers) as pool:
        metas = pool.map(_read_builtin_star, [(r, cfg.local_tz) for r in requests], chunksize=16)
        for r, m in zip(requests, metas):
            out[r[0]] = m
            if tick:
                tick(len(out), total)
    return out
