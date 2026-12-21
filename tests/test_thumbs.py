from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PIL import Image

from photolib.core import thumbs
from tests.fixtures.generate import make_file, make_image, make_mp4

EXIF_ORIENTATION = 0x0112


def test_thumbnail_is_cached_and_bounded(tmp_path: Path) -> None:
    src = make_image(tmp_path / "big.jpg", datetime(2020, 1, 1), size=(1200, 800))
    cache = tmp_path / "thumbs"
    out = thumbs.ensure_thumbnail(src, "abc123", "photo", cache, size=320)
    assert out == cache / "ab" / "abc123_320.jpg"
    with Image.open(out) as im:
        assert max(im.size) == 320 and im.size == (320, 213)
    mtime = out.stat().st_mtime_ns
    assert thumbs.ensure_thumbnail(src, "abc123", "photo", cache, size=320) == out
    assert out.stat().st_mtime_ns == mtime  # served from cache, not re-rendered


def test_thumbnail_respects_exif_orientation(tmp_path: Path) -> None:
    src = tmp_path / "rotated.jpg"
    exif = Image.Exif()
    exif[EXIF_ORIENTATION] = 6  # rotate 90 CW on display
    Image.new("RGB", (400, 200), (10, 20, 30)).save(src, "JPEG", exif=exif.tobytes())
    out = thumbs.ensure_thumbnail(src, "rot", "photo", tmp_path / "c", size=100)
    with Image.open(out) as im:
        assert im.size == (50, 100)


def test_raw_thumbnail_and_unreadable_files(tmp_path: Path) -> None:
    raw = make_image(tmp_path / "a.arw", datetime(2020, 1, 1), size=(300, 200))
    assert thumbs.ensure_thumbnail(raw, "raw1", "raw", tmp_path / "c") is not None
    junk = make_file(tmp_path / "broken.jpg", b"nope")
    assert thumbs.ensure_thumbnail(junk, "bad1", "photo", tmp_path / "c") is None


def test_video_without_ffmpeg_has_no_poster(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(thumbs, "find_ffmpeg", lambda: None)
    vid = make_mp4(tmp_path / "v.mp4", None)
    assert thumbs.ensure_thumbnail(vid, "vid1", "video", tmp_path / "c") is None


def test_load_image_scaled(tmp_path: Path) -> None:
    src = make_image(tmp_path / "big.jpg", size=(4000, 3000))
    im = thumbs.load_image(src, max_size=(1000, 1000))
    assert im.size == (1000, 750) and im.mode == "RGB"
