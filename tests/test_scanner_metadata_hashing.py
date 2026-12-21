from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

from photolib.core.config import ImportConfig
from photolib.core.hashing import hash_files, sha1_file
from photolib.core.metadata import read_metadata
from photolib.core.scanner import scan
from tests.conftest import (
    IST,
    SAMPLE_DUPLICATES,
    SAMPLE_EXPECTED,
    SAMPLE_JUNK,
    SAMPLE_SIDECARS,
    SAMPLE_UNSUPPORTED,
)
from tests.fixtures.generate import make_file, make_image, make_mp4, make_sony_clip_xml


def _rels(paths: list[Path], root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in paths}


def test_scan_classifies_sample_dump(sample_dump: Path) -> None:
    result = scan(sample_dump)
    media = {f.relpath.as_posix() for f in result.files}
    assert media == set(SAMPLE_EXPECTED) | set(SAMPLE_DUPLICATES)
    assert _rels(result.junk, sample_dump) == set(SAMPLE_JUNK)
    assert _rels(result.unsupported, sample_dump) == set(SAMPLE_UNSUPPORTED)
    clip = sample_dump / "PRIVATE/M4ROOT/CLIP"
    assert result.sidecars == {clip / "C0001.MP4": clip / "C0001M01.XML"}
    assert set(SAMPLE_SIDECARS) == {"PRIVATE/M4ROOT/CLIP/C0001M01.XML"}


def test_scan_kinds_and_sizes(sample_dump: Path) -> None:
    by_rel = {f.relpath.as_posix(): f for f in scan(sample_dump).files}
    assert by_rel["Family/2019 Diwali/Pune/DSC01234.ARW"].kind == "raw"
    assert by_rel["Family/2019 Diwali/Pune/DSC01234.JPG"].kind == "photo"
    assert by_rel["PRIVATE/M4ROOT/CLIP/C0001.MP4"].kind == "video"
    f = by_rel["Oct 2019 Goa/beach.jpg"]
    assert f.size == f.path.stat().st_size


def test_scan_skips_duplicates_folder_and_junk_dirs(dump: Path) -> None:
    make_image(dump / "_duplicates/old/a.jpg")
    make_image(dump / ".thumbnails/t.jpg")
    make_image(dump / "Trip/.trashes/x.jpg")
    make_image(dump / "Trip/keep.JPEG")
    result = scan(dump)
    assert [f.relpath.as_posix() for f in result.files] == ["Trip/keep.JPEG"]


def test_xml_without_video_is_unsupported(dump: Path) -> None:
    make_sony_clip_xml(dump / "C0009M01.XML", datetime(2019, 1, 1, tzinfo=IST))
    assert _rels(scan(dump).unsupported, dump) == {"C0009M01.XML"}


def test_read_metadata_builtin(dump: Path, cfg: ImportConfig) -> None:
    jpg = make_image(dump / "a.jpg", datetime(2019, 10, 27, 18, 32, 5), make="SONY", model="ILCE-6100", size=(40, 30))
    raw = make_image(dump / "a.arw", datetime(2019, 10, 27, 18, 32, 5), make="SONY", model="ILCE-6100")
    plain = make_image(dump / "b.jpg")
    vid = make_mp4(dump / "v.mp4", datetime(2020, 2, 2, 4, 40, 10, tzinfo=timezone.utc), duration_s=12.5)
    clip = make_mp4(dump / "C0001.MP4", None)
    xml = make_sony_clip_xml(dump / "C0001M01.XML", datetime(2019, 10, 27, 19, 0, 0, tzinfo=IST))
    broken = make_file(dump / "broken.jpg", b"not a jpeg")

    metas = read_metadata(
        [(jpg, "photo", None), (raw, "raw", None), (plain, "photo", None),
         (vid, "video", None), (clip, "video", xml), (broken, "photo", None)],
        cfg,
    )
    assert metas[jpg].taken_at == datetime(2019, 10, 27, 18, 32, 5)
    assert metas[jpg].taken_source == "exif"
    assert metas[jpg].camera == "SONY ILCE-6100"
    assert metas[jpg].make == "SONY"
    assert (metas[jpg].width, metas[jpg].height) == (40, 30)
    assert metas[raw].taken_at == datetime(2019, 10, 27, 18, 32, 5)
    assert metas[plain].taken_at is None
    assert metas[vid].taken_at == datetime(2020, 2, 2, 10, 10, 10)  # UTC -> IST
    assert metas[vid].taken_source == "video"
    assert metas[vid].duration == 12.5
    assert metas[clip].taken_at == datetime(2019, 10, 27, 19, 0, 0)
    assert metas[clip].taken_source == "xml"
    assert metas[clip].camera == "Sony ILCE-6100"
    assert metas[broken].taken_at is None


def test_read_metadata_parallel_matches_serial(dump: Path) -> None:
    files = [
        (make_image(dump / f"p{i}.jpg", datetime(2019, 1, 1 + i, 10, 0, 0)), "photo", None)
        for i in range(6)
    ]
    serial = read_metadata(files, ImportConfig(local_tz=IST, use_exiftool=False))
    parallel = read_metadata(
        files, ImportConfig(local_tz=IST, use_exiftool=False, parallel_threshold=2, workers=2)
    )
    assert serial == parallel


def test_sha1(dump: Path) -> None:
    p = make_file(dump / "x.bin", b"hello" * 100_000)
    assert sha1_file(p) == hashlib.sha1(b"hello" * 100_000).hexdigest()


def test_hash_files_parallel_matches_serial(dump: Path) -> None:
    paths = [make_file(dump / f"f{i}.bin", bytes([i]) * 5000) for i in range(8)]
    assert hash_files(paths, parallel_threshold=100) == hash_files(paths, parallel_threshold=2, workers=2)
