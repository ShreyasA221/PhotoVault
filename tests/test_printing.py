"""Milestone 6: print queue for lab prints (CLAUDE.md §13)."""

from __future__ import annotations

import io
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from PIL import Image, ImageCms

from photolib.core import printing
from photolib.core.browse import BrowseFilter, query_items
from photolib.core.db import SCHEMA_VERSION, Library
from photolib.core.hashing import sha1_file


def _id(lib: Library, filename: str) -> int:
    return lib.conn.execute("SELECT id FROM items WHERE filename = ?", (filename,)).fetchone()[0]


def _add_photo(lib: Library, name: str, image_bytes: bytes, *, kind: str = "photo",
               width: int | None = None, height: int | None = None) -> int:
    """Put a file straight into the library (for formats the import fixtures don't make)."""
    rel = f"Library/2022/2022-05/{name}"
    path = lib.root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(image_bytes)
    cur = lib.conn.execute(
        """INSERT INTO items(rel_path, filename, original_name, original_relpath, kind, taken_at, size, sha1,
                             width, height, on_laptop, added_at)
           VALUES (?, ?, ?, ?, ?, '2022-05-01T10:00:00', ?, ?, ?, ?, 1, '2022-05-02T00:00:00')""",
        (rel, name, name, name, kind, len(image_bytes), sha1_file(path), width, height),
    )
    lib.conn.commit()
    return cur.lastrowid


def _jpeg(size=(1600, 1200), color=(200, 30, 30), **save) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG", **save)
    return buf.getvalue()


def _rotated_jpeg() -> bytes:
    """1600x1200 pixels with EXIF orientation 6: shown as 1200x1600 (portrait). Left half red."""
    img = Image.new("RGB", (1600, 1200), (0, 0, 255))
    img.paste((255, 0, 0), (0, 0, 800, 1200))
    exif = Image.Exif()
    exif[0x0112] = 6
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif.tobytes(), quality=95)
    return buf.getvalue()


def test_queue_export_print_and_add_again(imported: Library) -> None:
    conn = imported.conn
    a, b = _id(imported, "20191027_183205.jpg"), _id(imported, "20191028_091500.jpg")
    r = printing.toggle(conn, [a, b])
    assert sorted(r.added) == sorted([a, b]) and not r.printed_before
    assert printing.state(conn, a) == ("queued", None)
    assert printing.queued_count(conn) == 2
    # P again on the same photos takes them out
    r = printing.toggle(conn, [a])
    assert r.removed == [a] and printing.state(conn, a) == ("none", None)
    printing.toggle(conn, [a])

    res = printing.export(imported)
    assert res.exported == 2 and not res.failed
    dest = imported.root / "To Be Printed"
    assert sorted(p.name for p in dest.iterdir()) == ["20191027_183205.jpg", "20191028_091500.jpg"]
    assert printing.queued_count(conn) == 0 and printing.exported_count(conn) == 2
    assert printing.state(conn, a)[0] == "exported"

    assert printing.mark_printed(conn, today=date(2026, 12, 21)) == 2
    assert printing.state(conn, a) == ("printed", "2026-12-21")
    # re-adding a printed photo needs a yes
    r = printing.toggle(conn, [a, b])
    assert r.added == [] and r.printed_before == {a: "2026-12-21", b: "2026-12-21"}
    assert r.question.startswith("2 of these photos were printed before")
    assert printing.toggle(conn, [a]).question == "Printed on 21 Dec 2026. Add again?"
    r = printing.queue(conn, [a], again=True)
    assert r.added == [a] and printing.state(conn, a)[0] == "queued"
    # history: one row per print
    assert conn.execute("SELECT COUNT(*) FROM print_items WHERE item_id = ?", (a,)).fetchone()[0] == 2
    # a new export adds to the same folder without overwriting the first copy
    printing.export(imported)
    assert sorted(p.name for p in dest.iterdir()) == ["20191027_183205.jpg", "20191027_183205_2.jpg",
                                                      "20191028_091500.jpg"]


def test_videos_are_rejected(imported: Library) -> None:
    vid = imported.conn.execute("SELECT id FROM items WHERE kind = 'video' LIMIT 1").fetchone()[0]
    r = printing.toggle(imported.conn, [vid])
    assert r.videos == [vid] and r.added == [] and printing.queued_count(imported.conn) == 0


def test_originals_unchanged_after_export(imported: Library) -> None:
    rows = imported.conn.execute("SELECT id, rel_path FROM items WHERE kind <> 'video'").fetchall()
    before = {rel: sha1_file(imported.root / rel) for _i, rel in rows}
    printing.queue(imported.conn, [i for i, _r in rows])
    res = printing.export(imported)
    assert res.exported == len(rows) and not res.failed  # every photo, incl. the RAW
    assert {rel: sha1_file(imported.root / rel) for _i, rel in rows} == before


def _exported(lib: Library, item_id: int) -> Image.Image:
    printing.queue(lib.conn, [item_id])
    res = printing.export(lib)
    assert not res.failed, res.failed
    name = lib.conn.execute("SELECT export_path FROM print_items WHERE item_id = ?", (item_id,)).fetchone()[0]
    img = Image.open(printing.print_dir(lib) / name)
    img.load()
    return img


def _is_srgb(img: Image.Image) -> bool:
    icc = img.info.get("icc_profile")
    if not icc:
        return False
    desc = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(icc)))
    return "srgb" in desc.lower()


def test_rotation_is_applied_to_the_pixels(imported: Library) -> None:
    item = _add_photo(imported, "20220501_100000.jpg", _rotated_jpeg(), width=1600, height=1200)
    img = _exported(imported, item)
    assert img.format == "JPEG" and img.size == (1200, 1600)
    assert img.getexif().get(0x0112, 1) == 1  # no rotation tag left for the lab to ignore
    # orientation 6 = rotate 90° clockwise: the red left half ends up on top
    assert img.getpixel((600, 100))[0] > 200 and img.getpixel((600, 1500))[2] > 200
    assert _is_srgb(img)


def test_heic_is_converted_to_jpeg(imported: Library) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), (10, 200, 10)).save(buf, "HEIF")
    item = _add_photo(imported, "20220501_100001.heic", buf.getvalue(), width=640, height=480)
    img = _exported(imported, item)
    assert img.format == "JPEG" and img.size == (640, 480) and _is_srgb(img)
    name = imported.conn.execute("SELECT export_path FROM print_items WHERE item_id = ?", (item,)).fetchone()[0]
    assert name == "20220501_100001.jpg"


def _fake_raw() -> bytes:
    """TIFF-based RAW: a tiny first image (like the ARW thumbnail) plus a full-size embedded JPEG preview."""
    buf = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6  # camera held upright
    Image.new("RGB", (160, 120), (90, 90, 90)).save(buf, "TIFF", exif=exif.tobytes())
    return buf.getvalue() + _jpeg((2400, 1600), (240, 200, 20), quality=90)


def test_raw_uses_its_full_size_preview(imported: Library) -> None:
    item = _add_photo(imported, "20220501_100002.arw", _fake_raw(), kind="raw", width=6000, height=4000)
    img = _exported(imported, item)
    assert img.format == "JPEG" and img.size == (1600, 2400)  # the big preview, turned upright
    assert img.getpixel((800, 1200))[0] > 200 and _is_srgb(img)


def test_other_colour_profiles_become_srgb(imported: Library) -> None:
    # a photo tagged with a non-sRGB profile (built here from Lab, which Pillow can make offline)
    lab = ImageCms.ImageCmsProfile(ImageCms.createProfile("LAB"))
    img = Image.new("LAB", (400, 300), (50, 10, 10))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", icc_profile=lab.tobytes())
    item = _add_photo(imported, "20220501_100003.jpg", buf.getvalue(), width=400, height=300)
    out = _exported(imported, item)
    assert _is_srgb(out) and out.mode == "RGB"


def test_low_resolution_warning(imported: Library) -> None:
    small = _id(imported, "20210304_WA0012.jpg")  # 16x12 WhatsApp image
    big = _add_photo(imported, "20220501_100004.jpg", _jpeg((2000, 1500)), width=2000, height=1500)
    printing.queue(imported.conn, [small, big])
    entries = {e.item_id: e for e in printing.entries(imported)}
    assert entries[small].low_res and not entries[big].low_res
    assert entries[big].long_side == 2000


def test_clear_copies_removes_only_our_printed_files(imported: Library) -> None:
    a = _id(imported, "20191027_183205.jpg")
    printing.queue(imported.conn, [a])
    printing.export(imported)
    dest = printing.print_dir(imported)
    (dest / "my notes.txt").write_text("keep me", encoding="utf-8")
    # not printed yet: nothing is removed
    assert printing.clear_copies(imported) == (0, 2)
    printing.mark_printed(imported.conn)
    removed, left = printing.clear_copies(imported)
    assert (removed, left) == (1, 1)
    assert [p.name for p in dest.iterdir()] == ["my notes.txt"]


def test_print_folder_setting(imported: Library, tmp_path: Path) -> None:
    assert printing.print_dir(imported) == imported.root / "To Be Printed"
    imported.set_setting("print_dir", str(tmp_path / "lab"))
    a = _id(imported, "20191027_183205.jpg")
    printing.queue(imported.conn, [a])
    printing.export(imported)
    assert (tmp_path / "lab" / "20191027_183205.jpg").is_file()


def test_export_can_stop_and_continue(imported: Library) -> None:
    ids = [r[0] for r in imported.conn.execute("SELECT id FROM items WHERE kind = 'photo'")]
    printing.queue(imported.conn, ids)
    calls = {"n": 0}

    def stop() -> bool:
        calls["n"] += 1
        return calls["n"] > 2

    first = printing.export(imported, should_stop=stop)
    assert first.stopped and first.exported == 2
    second = printing.export(imported)
    assert first.exported + second.exported == len(ids)
    assert not list(printing.print_dir(imported).glob("*" + printing.PARTIAL_SUFFIX))


def test_print_filters_and_tile_state(imported: Library) -> None:
    conn = imported.conn
    a, b = _id(imported, "20191027_183205.jpg"), _id(imported, "20191028_091500.jpg")
    printing.queue(conn, [a, b])
    printing.export(imported)
    printing.mark_printed(conn)
    printing.queue(conn, [_id(imported, "20200105_100000.jpg")])
    ids = lambda f: {i.id for i in query_items(conn, f)}  # noqa: E731
    assert ids(BrowseFilter(printing="printed")) == {a, b}
    assert ids(BrowseFilter(printing="queued")) == {_id(imported, "20200105_100000.jpg")}
    not_printed = ids(BrowseFilter(printing="not_printed"))
    assert a not in not_printed and not any(
        i.kind == "video" for i in query_items(conn, BrowseFilter(printing="not_printed")))
    states = {i.id: i.print_state for i in query_items(conn, BrowseFilter())}
    assert states[a] == "printed" and states[_id(imported, "20200105_100000.jpg")] == "queued"
    assert BrowseFilter(printing="printed").describe() == "printed"
    assert BrowseFilter.from_json(BrowseFilter(printing="queued", year=2019).to_json()).printing == "queued"


def test_old_library_gets_the_print_table(library_root: Path) -> None:
    lib = Library.open(library_root)
    lib.conn.execute("DROP TABLE print_items")
    lib.conn.execute("PRAGMA user_version=1")
    lib.conn.commit()
    lib.close()
    lib = Library.open(library_root)
    assert lib.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    cols = {r[1] for r in lib.conn.execute("PRAGMA table_info(print_items)")}
    assert {"export_path", "export_sha1"} <= cols
    lib.close()


def test_schema_2_library_gets_the_export_hash_column(library_root: Path) -> None:
    lib = Library.open(library_root)
    lib.conn.executescript("""
        DROP TABLE print_items;
        CREATE TABLE print_items (id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL, status TEXT NOT NULL,
            added_at TEXT NOT NULL, exported_at TEXT, printed_at TEXT, export_path TEXT);
        PRAGMA user_version=2;""")
    lib.close()
    lib = Library.open(library_root)
    assert "export_sha1" in {r[1] for r in lib.conn.execute("PRAGMA table_info(print_items)")}
    assert lib.conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    lib.close()


def test_clear_copies_leaves_an_edited_copy(imported: Library) -> None:
    a, b = _id(imported, "20191027_183205.jpg"), _id(imported, "20191028_091500.jpg")
    printing.queue(imported.conn, [a, b])
    printing.export(imported)
    printing.mark_printed(imported.conn)
    dest = printing.print_dir(imported)
    edited = dest / "20191028_091500.jpg"
    edited.write_bytes(edited.read_bytes() + b"cropped by hand")
    assert printing.clear_copies(imported) == (1, 1)
    assert [p.name for p in dest.iterdir()] == ["20191028_091500.jpg"]


def test_undo_import_removes_print_history(imported: Library) -> None:
    from photolib.core.importer import undo_import

    printing.queue(imported.conn, [_id(imported, "20191027_183205.jpg")])
    imp = imported.conn.execute("SELECT id FROM imports").fetchone()[0]
    assert not undo_import(imported, imp).errors
    assert imported.conn.execute("SELECT COUNT(*) FROM print_items").fetchone()[0] == 0


def test_check_constraint(imported: Library) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        imported.conn.execute(
            "INSERT INTO print_items(item_id, status, added_at) VALUES (?, 'lost', 'x')",
            (_id(imported, "20191027_183205.jpg"),))
