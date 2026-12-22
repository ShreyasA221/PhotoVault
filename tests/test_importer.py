from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

import pytest

from photolib.core import fileops
from photolib.core.config import ImportConfig
from photolib.core.db import Library
from photolib.core.hashing import sha1_file
from photolib.core.importer import (
    execute_plan,
    format_report,
    plan_import,
    recover_pending,
    undo_import,
)
from tests.conftest import (
    SAMPLE_DUPLICATES,
    SAMPLE_EXPECTED,
    SAMPLE_JUNK,
    SAMPLE_SIDECARS,
    SAMPLE_UNSUPPORTED,
    SONY,
)
from tests.fixtures.generate import make_image


def snapshot(root: Path) -> dict[str, str]:
    """relpath -> sha1 of every file under root."""
    root = fileops.long_path(root)
    return {
        p.relative_to(root).as_posix(): sha1_file(p)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def item_tags(lib: Library, rel_path: str) -> set[str]:
    rows = lib.conn.execute(
        "SELECT t.name FROM tags t JOIN item_tags it ON it.tag_id = t.id "
        "JOIN items i ON i.id = it.item_id WHERE i.rel_path = ?",
        (rel_path,),
    ).fetchall()
    return {r[0] for r in rows}


@pytest.fixture
def lib(library_root: Path):
    library = Library.open(library_root)
    yield library
    library.close()


# ---------------------------------------------------------------- planning


def test_plan_targets(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    plan = plan_import(sample_dump, lib, cfg)
    assert {i.file.relpath.as_posix(): i.target_rel for i in plan.items} == SAMPLE_EXPECTED
    sidecars = {
        i.sidecar.relative_to(sample_dump).as_posix(): i.sidecar_target_rel
        for i in plan.items
        if i.sidecar
    }
    assert sidecars == SAMPLE_SIDECARS
    assert {d.file.relpath.as_posix(): d.duplicate_of for d in plan.duplicates} == {
        dup: SAMPLE_EXPECTED[orig] for dup, orig in SAMPLE_DUPLICATES.items()
    }
    assert {p.relative_to(sample_dump).as_posix() for p in plan.junk} == set(SAMPLE_JUNK)
    assert {p.relative_to(sample_dump).as_posix() for p in plan.unsupported} == set(SAMPLE_UNSUPPORTED)


def test_plan_dates_tags_and_pairs(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    plan = plan_import(sample_dump, lib, cfg)
    by_rel = {i.file.relpath.as_posix(): i for i in plan.items}

    jpg = by_rel["Family/2019 Diwali/Pune/DSC01234.JPG"]
    raw = by_rel["Family/2019 Diwali/Pune/DSC01234.ARW"]
    assert jpg.paired_raw is raw
    assert (jpg.date.source, jpg.date.confidence) == ("exif", "high")
    assert jpg.source == "Camera"
    # the duplicate's folder tags are merged onto the kept item
    assert set(jpg.tags) == {"Family", "Diwali", "Pune", "Backup", "Diwali pics"}

    wa = by_rel["WhatsApp Images/IMG-20210304-WA0012.jpg"]
    assert (wa.source, wa.tags, wa.date.source, wa.date.confidence) == ("WhatsApp", [], "filename", "medium")
    assert by_rel["Pictures/Screenshot_20200101-101010.png"].source == "Screenshot"
    assert by_rel["Oct 2019 Goa/beach.jpg"].date.source == "folder"
    assert by_rel["Old stuff/scan001.jpg"].date.confidence == "low"
    assert by_rel["Old stuff/scan002.jpg"].date.taken_at is None
    assert by_rel["PRIVATE/M4ROOT/CLIP/C0001.MP4"].date.source == "xml"
    assert set(by_rel["कुटुंब/दिवाळी 2020/photo.jpg"].tags) == {"कुटुंब", "दिवाळी"}

    assert ["Diwali", "Diwali pics"] in plan.merge_suggestions


def test_plan_is_a_dry_run(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    before = snapshot(sample_dump)
    plan_import(sample_dump, lib, cfg)
    assert snapshot(sample_dump) == before
    assert not any((lib.root / "Photos").rglob("*"))
    assert lib.conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0
    assert lib.conn.execute("SELECT COUNT(*) FROM moves").fetchone()[0] == 0


def test_plan_without_library(sample_dump: Path, cfg: ImportConfig) -> None:
    plan = plan_import(sample_dump, None, cfg)
    assert len(plan.items) == len(SAMPLE_EXPECTED)
    assert len(plan.duplicates) == 1


def test_report(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    report = format_report(plan_import(sample_dump, lib, cfg))
    for expected in [
        "Files to import: 14",
        "Duplicates: 1",
        "Undated: 1",
        "Low-confidence dates: 1",
        "RAW+JPG pairs: 1",
        "2019-10: 6",
        "Diwali",
        "Diwali / Diwali pics",
        "Unsupported (left in dump): 1",
        "notes.txt",
    ]:
        assert expected in report, f"{expected!r} missing from report:\n{report}"


# ---------------------------------------------------------------- moving


def test_execute_moves_files_and_records_everything(
    sample_dump: Path, lib: Library, cfg: ImportConfig
) -> None:
    before = snapshot(sample_dump)
    result = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    assert result.status == "done"
    assert result.errors == []

    for src, target in {**SAMPLE_EXPECTED, **SAMPLE_SIDECARS}.items():
        assert sha1_file(lib.root / target) == before[src], target
        assert not (sample_dump / src).exists()
    dup = sample_dump / "Duplicates/Backup/Diwali pics/DSC01234.JPG"
    assert sha1_file(dup) == before["Backup/Diwali pics/DSC01234.JPG"]
    # junk and unsupported files stay where they were
    for rel in SAMPLE_JUNK + SAMPLE_UNSUPPORTED:
        assert (sample_dump / rel).exists()

    db = lib.conn
    assert db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 14
    assert db.execute("SELECT COUNT(*) FROM moves WHERE moved_at IS NOT NULL").fetchone()[0] == 16
    assert db.execute("SELECT COUNT(*) FROM moves WHERE moved_at IS NULL").fetchone()[0] == 0
    status, count = db.execute("SELECT status, file_count FROM imports WHERE id = ?", (result.import_id,)).fetchone()
    assert (status, count) == ("done", 14)

    row = db.execute(
        "SELECT original_name, original_relpath, kind, taken_at, date_source, date_confidence, "
        "size, sha1, camera, source, on_laptop, paired_raw_id FROM items WHERE rel_path = ?",
        ("Photos/2019/2019-10/20191027_183205.jpg",),
    ).fetchone()
    assert row[:6] == ("DSC01234.JPG", "Family/2019 Diwali/Pune/DSC01234.JPG", "photo",
                       "2019-10-27T18:32:05", "exif", "high")
    assert row[6] == (lib.root / "Photos/2019/2019-10/20191027_183205.jpg").stat().st_size
    assert row[7] == before["Family/2019 Diwali/Pune/DSC01234.JPG"]
    assert row[8:11] == ("SONY ILCE-6100", "Camera", 1)
    raw_id = db.execute("SELECT id FROM items WHERE rel_path = ?",
                        ("Photos/2019/2019-10/20191027_183205.arw",)).fetchone()[0]
    assert row[11] == raw_id

    assert item_tags(lib, "Photos/2019/2019-10/20191027_183205.jpg") == {
        "Family", "Diwali", "Pune", "Backup", "Diwali pics", "Camera"
    }
    assert item_tags(lib, "Photos/2021/2021-03/20210304_WA0012.jpg") == {"WhatsApp"}
    undated = db.execute("SELECT taken_at, date_source FROM items WHERE rel_path = ?",
                         ("Photos/Undated/scan002.jpg",)).fetchone()
    assert undated == (None, None)


def test_undo_restores_the_dump_exactly(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    before = snapshot(sample_dump)
    result = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)

    undo = undo_import(lib, result.import_id)
    assert undo.errors == []
    assert undo.restored == 16
    assert snapshot(sample_dump) == before
    assert not [p for p in (lib.root / "Photos").rglob("*") if p.is_file()]
    db = lib.conn
    assert db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM item_tags").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM moves WHERE undone_at IS NULL").fetchone()[0] == 0
    assert db.execute("SELECT status FROM imports").fetchone()[0] == "undone"
    # importing again after an undo gives the same result
    again = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    assert again.status == "done"
    assert db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 14


def test_undo_twice_is_harmless(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    result = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    undo_import(lib, result.import_id)
    second = undo_import(lib, result.import_id)
    assert second.restored == 0


def test_undo_refuses_to_overwrite(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    result = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    squatter = sample_dump / "Oct 2019 Goa/beach.jpg"
    squatter.parent.mkdir()  # emptied folders are removed after an import
    squatter.write_bytes(b"something new")
    undo = undo_import(lib, result.import_id)
    assert len(undo.errors) == 1
    assert squatter.read_bytes() == b"something new"
    assert (lib.root / SAMPLE_EXPECTED["Oct 2019 Goa/beach.jpg"]).exists()
    assert undo.restored == 15


def test_second_import_findsDuplicates_in_library(
    sample_dump: Path, lib: Library, cfg: ImportConfig, dump: Path
) -> None:
    execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    kept = "Photos/2019/2019-10/20191027_183205.jpg"
    (dump / "Trips/Pune").mkdir(parents=True)
    shutil.copy2(lib.root / kept, dump / "Trips/Pune/copy.jpg")
    make_image(dump / "Trips/Pune/new.jpg", datetime(2019, 10, 27, 18, 32, 5), **SONY)

    plan = plan_import(dump, lib, cfg)
    assert [d.duplicate_of for d in plan.duplicates] == [kept]
    # same second as three existing library files -> next free suffix
    assert [i.target_rel for i in plan.items] == ["Photos/2019/2019-10/20191027_183205_3.jpg"]

    result = execute_plan(plan, lib, cfg)
    assert "Trips" in item_tags(lib, kept)
    assert (dump / "Duplicates/Trips/Pune/copy.jpg").exists()

    undo_import(lib, result.import_id)
    assert "Trips" not in item_tags(lib, kept)
    assert "Pune" in item_tags(lib, kept)  # added by the first import, kept
    assert (dump / "Trips/Pune/copy.jpg").exists()


def test_never_overwrites_an_existing_file(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    plan = plan_import(sample_dump, lib, cfg)
    target = lib.root / SAMPLE_EXPECTED["Oct 2019 Goa/beach.jpg"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"appeared after planning")

    result = execute_plan(plan, lib, cfg)
    assert len(result.errors) == 1
    assert target.read_bytes() == b"appeared after planning"
    assert (sample_dump / "Oct 2019 Goa/beach.jpg").exists()
    assert result.moved == 13


def test_interrupt_and_resume(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    before = snapshot(sample_dump)
    calls = {"n": 0}

    def stop_after_three() -> bool:
        calls["n"] += 1
        return calls["n"] > 3

    first = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg, should_stop=stop_after_three)
    assert first.status == "interrupted"
    assert 0 < first.moved < 14
    assert lib.conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == first.moved

    second = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    assert second.import_id == first.import_id  # resumed, not a new import
    assert second.status == "done"
    assert lib.conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 14
    for src, target in SAMPLE_EXPECTED.items():
        assert sha1_file(lib.root / target) == before[src]

    undo_import(lib, first.import_id)
    assert snapshot(sample_dump) == before


def test_recover_pending_move_after_crash(sample_dump: Path, lib: Library, cfg: ImportConfig) -> None:
    """A crash between moving a file and recording it leaves a pending move row."""
    src = sample_dump / "Oct 2019 Goa/beach.jpg"
    sha1 = sha1_file(src)
    dst = lib.root / "Photos/2019/2019-10/20191001_000000.jpg"
    import_id = lib.conn.execute(
        "INSERT INTO imports(started_at, dump_path, file_count, status) VALUES ('x', ?, 0, 'running')",
        (str(sample_dump),),
    ).lastrowid
    lib.conn.execute(
        "INSERT INTO moves(import_id, from_path, to_path, sha1) VALUES (?, ?, ?, ?)",
        (import_id, str(src), str(dst), sha1),
    )
    lib.conn.commit()
    dst.parent.mkdir(parents=True)
    src.replace(dst)  # the move happened, the DB never heard about it

    actions = recover_pending(lib)
    assert len(actions) == 1
    assert src.exists() and not dst.exists()
    assert lib.conn.execute("SELECT COUNT(*) FROM moves").fetchone()[0] == 0

    result = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    assert result.import_id == import_id
    assert result.moved == 14


def test_cross_volume_move_copies_verifies_then_deletes(
    sample_dump: Path, lib: Library, cfg: ImportConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fileops, "same_volume", lambda a, b: False)
    before = snapshot(sample_dump)
    result = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    assert result.errors == []
    for src, target in SAMPLE_EXPECTED.items():
        assert sha1_file(lib.root / target) == before[src]
        assert not (sample_dump / src).exists()


def test_cross_volume_copy_that_fails_verification_keeps_source(
    sample_dump: Path, lib: Library, cfg: ImportConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fileops, "same_volume", lambda a, b: False)
    real_copy = fileops.copy_file

    def corrupting_copy(src: Path, dst: Path) -> None:
        real_copy(src, dst)
        if dst.name == "20191001_000000.jpg":
            with open(dst, "r+b") as f:
                f.seek(-1, 2)
                last = f.read(1)
                f.seek(-1, 2)
                f.write(bytes([last[0] ^ 0xFF]))

    monkeypatch.setattr(fileops, "copy_file", corrupting_copy)
    result = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    assert len(result.errors) == 1
    assert (sample_dump / "Oct 2019 Goa/beach.jpg").exists()
    assert not (lib.root / "Photos/2019/2019-10/20191001_000000.jpg").exists()
    assert lib.conn.execute("SELECT COUNT(*) FROM moves WHERE moved_at IS NULL").fetchone()[0] == 0


def test_long_and_unicode_paths(dump: Path, lib: Library, cfg: ImportConfig) -> None:
    deep = dump
    for i in range(8):
        deep = deep / f"फोटो संग्रह {i} {'x' * 25}"
    deep_file = fileops.long_path(deep / "IMG_20200101_101010.jpg")
    make_image(deep_file)
    assert len(str(deep / "IMG_20200101_101010.jpg")) > 260

    before = snapshot(dump)
    result = execute_plan(plan_import(dump, lib, cfg), lib, cfg)
    assert result.errors == [] and result.moved == 1
    assert (lib.root / "Photos/2020/2020-01/20200101_101010.jpg").exists()
    undo_import(lib, result.import_id)
    assert snapshot(dump) == before


def test_scan_reports_how_far_it_has_got(sample_dump: Path, library_root: Path, cfg: ImportConfig) -> None:
    lib = Library.open(library_root)
    try:
        events: list[tuple[str, int, int]] = []
        stage = [""]

        def on_stage(text: str) -> None:
            stage[0] = text

        plan_import(sample_dump, lib, cfg, stage=on_stage,
                    progress=lambda done, total: events.append((stage[0], done, total)))
        reading = [e for e in events if e[0].startswith("Reading dates")]
        assert reading[-1][1] == reading[-1][2] > 0  # ends at "all of them"
        assert all(d <= t for _s, d, t in reading)
        looking = [e for e in events if e[0].startswith("Looking")]
        assert looking and looking[-1][2] == 0 and looking[-1][1] == reading[-1][2]  # the count found
        dupes = [e for e in events if e[0].startswith("Finding") and e[2]]
        assert dupes and dupes[-1][1] == dupes[-1][2]  # hashed every candidate
    finally:
        lib.close()


def test_opening_a_library_makes_its_inbox(tmp_path: Path) -> None:
    root = tmp_path / "PhotosLibrary" / "Home"
    Library.open(root).close()
    assert (root / "Inbox").is_dir()
    other = tmp_path / "elsewhere"
    lib = Library.open(root)
    lib.set_setting("dump_path", str(other))
    lib.close()
    (root / "Inbox").rmdir()
    Library.open(root).close()  # an Inbox chosen in Settings: no Inbox folder is made
    assert not (root / "Inbox").exists() and not other.exists()
