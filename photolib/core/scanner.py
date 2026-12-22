"""Walk the dump folder (CLAUDE.md §5 step 1)."""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from photolib.core.config import DUPLICATES_DIR, JUNK_DIRS, JUNK_FILES, VIDEO_EXTS, kind_for
from photolib.core.fileops import long_path, plain_path

_SIDECAR_RE = re.compile(r"^(?P<stem>.+)M\d{2}\.xml$", re.IGNORECASE)


@dataclass(frozen=True)
class ScannedFile:
    path: Path  # absolute, without the \\?\ prefix
    relpath: PurePosixPath  # relative to the dump folder
    size: int
    mtime: float
    kind: str  # photo | raw | video

    @property
    def folder_parts(self) -> tuple[str, ...]:
        return self.relpath.parent.parts


@dataclass
class ScanResult:
    files: list[ScannedFile] = field(default_factory=list)
    sidecars: dict[Path, Path] = field(default_factory=dict)  # video -> its XML
    junk: list[Path] = field(default_factory=list)
    unsupported: list[Path] = field(default_factory=list)


def _in_m4root_non_clip(rel_dirs: tuple[str, ...]) -> bool:
    """a6100 card metadata: inside M4ROOT, only CLIP\\ holds real media."""
    lowered = [d.casefold() for d in rel_dirs]
    if "m4root" not in lowered:
        return False
    after = lowered[lowered.index("m4root") + 1 :]
    return after[:1] != ["clip"]


def scan(dump: Path, found: Callable[[int], None] | None = None) -> ScanResult:
    """Every file under ``dump``, sorted out. ``found(n)`` hears the count of photos and videos so far."""
    dump = plain_path(long_path(dump))
    result = ScanResult()
    xmls: list[tuple[Path, tuple[str, ...]]] = []
    files_by_dir: dict[tuple[str, ...], dict[str, ScannedFile]] = {}

    def walk(directory: Path, rel_dirs: tuple[str, ...]) -> None:
        with os.scandir(long_path(directory)) as it:
            entries = sorted(it, key=lambda e: e.name.casefold())
        for entry in entries:
            name = entry.name
            path = directory / name
            if entry.is_dir(follow_symlinks=False):
                if name.casefold() in JUNK_DIRS or (not rel_dirs and name == DUPLICATES_DIR):
                    continue
                walk(path, (*rel_dirs, name))
                continue
            if not entry.is_file(follow_symlinks=False):
                continue
            if name.casefold() in JUNK_FILES or _in_m4root_non_clip(rel_dirs):
                result.junk.append(path)
                continue
            ext = os.path.splitext(name)[1]
            kind = kind_for(ext)
            if kind is None:
                if ext.casefold() == ".xml":
                    xmls.append((path, rel_dirs))
                else:
                    result.unsupported.append(path)
                continue
            st = entry.stat()
            f = ScannedFile(
                path=path,
                relpath=PurePosixPath(*rel_dirs, name),
                size=st.st_size,
                mtime=st.st_mtime,
                kind=kind,
            )
            result.files.append(f)
            if found and len(result.files) % 100 == 0:
                found(len(result.files))
            files_by_dir.setdefault(rel_dirs, {})[name.casefold()] = f

    walk(dump, ())
    if found:
        found(len(result.files))

    for xml, rel_dirs in xmls:
        video = None
        if m := _SIDECAR_RE.match(xml.name):
            siblings = files_by_dir.get(rel_dirs, {})
            for ext in VIDEO_EXTS:
                if cand := siblings.get(f"{m['stem']}{ext}".casefold()):
                    video = cand
                    break
        if video:
            result.sidecars[video.path] = xml
        else:
            result.unsupported.append(xml)
    return result
