"""Constants and import settings."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import tzinfo
from pathlib import Path

PHOTO_EXTS = frozenset({".jpg", ".jpeg", ".heic", ".heif", ".png", ".webp"})
RAW_EXTS = frozenset({".arw", ".cr2", ".cr3", ".nef", ".dng"})
VIDEO_EXTS = frozenset({".mp4", ".mov", ".avi", ".mts", ".m2ts", ".3gp", ".mkv"})

JUNK_FILES = frozenset({"thumbs.db", "desktop.ini", ".ds_store"})
JUNK_DIRS = frozenset({".trashes", ".thumbnails"})

# One library's folder:  <collection>\<library>\Photos  Inbox  Prints  .photoapp
# (the collection folder, e.g. PhotosLibrary\, holds the program and the libraries)
DUPLICATES_DIR = "Duplicates"  # inside the inbox
DUMP_DIR = "Inbox"  # drop folders here to import
LIBRARY_DIR = "Photos"  # the sorted photos and videos: Photos\YYYY\YYYY-MM
UNDATED_DIR = "Undated"
APP_DIR = ".photoapp"
DB_NAME = "library.db"
BACKUP_MARK = ".backup"  # only in a library's copy on a backup drive (holds the drive ID)
OLD_LIBRARY_DIR = "Library"  # test versions before the PhotosLibrary layout

DEFAULT_TAG_IGNORE: tuple[str, ...] = (
    "DCIM",
    "100MSDCF",
    "Camera",
    "New folder",
    "Photos",
    "WhatsApp Images",
    "WhatsApp Video",
    "Pictures",
    "Images",
    "Misc",
)

# Camera card structure: never tags, not user-editable.
STRUCTURAL_DIRS = frozenset(
    {"dcim", "private", "m4root", "clip", "avchd", "bdmv", "stream", "sub", "thmbnl"}
)


def kind_for(ext: str) -> str | None:
    ext = ext.lower()
    if ext in PHOTO_EXTS:
        return "photo"
    if ext in RAW_EXTS:
        return "raw"
    if ext in VIDEO_EXTS:
        return "video"
    return None


@dataclass
class ImportConfig:
    tag_ignore: list[str] = field(default_factory=lambda: list(DEFAULT_TAG_IGNORE))
    # Time zone that QuickTime UTC times are converted into. None = this PC's zone.
    local_tz: tzinfo | None = None
    use_exiftool: bool = True
    exiftool_path: Path | None = None
    # Worker processes for hashing/metadata; None = os.cpu_count().
    workers: int | None = None
    # Below this many files, work runs in-process (pool start-up costs more).
    parallel_threshold: int = 200
