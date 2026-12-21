"""Milestone 4: backup drives, sync, verify, _Removed, video offload (CLAUDE.md §7)."""

from __future__ import annotations

import shutil
from contextlib import closing
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from photolib.core import backup
from photolib.core.backup import ARCHIVE_DIR, ID_FILE, REMOVED_DIR
from photolib.core.db import Library
from photolib.core.hashing import sha1_file
from photolib.core.importer import undo_import


@pytest.fixture
def drives(tmp_path: Path) -> tuple[Path, Path]:
    a, b = tmp_path / "driveA", tmp_path / "driveB"
    a.mkdir()
    b.mkdir()
    return a, b


def _connected(lib: Library, *roots: Path) -> list[backup.ConnectedDrive]:
    return backup.find_connected(lib, roots=list(roots))


def _items(lib: Library) -> list[tuple[int, str, str, str]]:
    return lib.conn.execute(
        "SELECT id, rel_path, sha1, kind FROM items WHERE deleted_at IS NULL ORDER BY id"
    ).fetchall()


def test_add_target_writes_id_file_and_labels(imported: Library, drives: tuple[Path, Path]) -> None:
    a, b = drives
    ta = backup.add_target(imported, a)
    tb = backup.add_target(imported, b)
    assert (ta.label, tb.label) == ("Drive A", "Drive B")
    assert (a / ARCHIVE_DIR / ID_FILE).read_text(encoding="utf-8").strip() == ta.uuid
    # adding the same drive again (even via its PhotoArchive folder) does not add a target
    assert backup.add_target(imported, a / ARCHIVE_DIR).id == ta.id
    assert len(backup.list_targets(imported.conn)) == 2
    # at most two drives
    c = a.parent / "driveC"
    c.mkdir()
    with pytest.raises(backup.BackupError):
        backup.add_target(imported, c)
    assert not (c / ARCHIVE_DIR).exists()
    # never inside the library
    backup.rename_target(imported.conn, ta.id, "Blue WD")
    assert backup.list_targets(imported.conn)[0].label == "Blue WD"


def test_add_target_refuses_folder_inside_library(imported: Library) -> None:
    with pytest.raises(backup.BackupError):
        backup.add_target(imported, imported.root / "inside")


def test_drives_found_by_id_not_letter(imported: Library, drives: tuple[Path, Path], tmp_path: Path) -> None:
    a, _ = drives
    t = backup.add_target(imported, a)
    # the same drive shows up under a different "letter"
    moved = tmp_path / "otherletter"
    shutil.move(str(a), str(moved))
    found = _connected(imported, tmp_path / "missing", moved)
    assert [(d.target.id, d.archive) for d in found] == [(t.id, moved / ARCHIVE_DIR)]
    # an unknown archive is ignored
    stranger = tmp_path / "stranger" / ARCHIVE_DIR
    stranger.mkdir(parents=True)
    (stranger / ID_FILE).write_text("not-ours", encoding="utf-8")
    assert len(_connected(imported, moved, tmp_path / "stranger")) == 1


def test_sync_copies_verifies_and_records(imported: Library, drives: tuple[Path, Path]) -> None:
    a, _ = drives
    backup.add_target(imported, a)
    (drive,) = _connected(imported, a)
    progress: list[tuple[int, int]] = []
    result = backup.sync(imported, drive, progress=lambda done, total, _name: progress.append((done, total)))
    items = _items(imported)
    assert result.copied == len(items) and not result.failed
    for _id, rel, sha1, _kind in items:
        assert sha1_file(drive.archive / rel) == sha1
    # sidecar XML that came with the a6100 clip is copied too
    assert (drive.archive / "Library/2019/2019-10/20191027_190000.xml").is_file()
    # the database travels with the photos
    db_copy = drive.archive / "library.db"
    with closing(sqlite3.connect(db_copy)) as c:
        assert c.execute("SELECT COUNT(*) FROM items").fetchone()[0] == len(items)
    rows = imported.conn.execute(
        "SELECT COUNT(*) FROM backup_files WHERE target_id = ? AND verified_at IS NOT NULL", (drive.target.id,)
    ).fetchone()[0]
    assert rows == len(items)
    assert backup.list_targets(imported.conn)[0].last_sync_at
    assert progress and progress[-1][0] == progress[-1][1]
    assert not list(drive.archive.rglob("*" + backup.PARTIAL_SUFFIX))
    # a second sync has nothing to do
    again = backup.sync(imported, drive)
    assert (again.copied, again.adopted, again.removed) == (0, 0, 0)


def test_sync_adopts_existing_copy_and_replaces_wrong_one(imported: Library, drives: tuple[Path, Path]) -> None:
    a, _ = drives
    backup.add_target(imported, a)
    (drive,) = _connected(imported, a)
    backup.sync(imported, drive)
    _id, rel, _sha1, _k = _items(imported)[0]
    # lose the records (e.g. an old database), and damage one file on the drive keeping its size
    imported.conn.execute("DELETE FROM backup_files")
    imported.conn.commit()
    bad = drive.archive / rel
    data = bytearray(bad.read_bytes())
    data[-1] ^= 0xFF
    bad.write_bytes(bytes(data))
    result = backup.sync(imported, drive)
    assert result.adopted == len(_items(imported)) - 1
    assert result.copied == 1
    # the damaged copy was not deleted: it went to _Removed
    assert (drive.archive / REMOVED_DIR / rel).read_bytes() == bytes(data)
    assert sha1_file(bad) == _sha1_of(imported, rel)


def _sha1_of(lib: Library, rel: str) -> str:
    return lib.conn.execute("SELECT sha1 FROM items WHERE rel_path = ?", (rel,)).fetchone()[0]


def test_laptop_deletion_moves_drive_copy_to_removed(imported: Library, drives: tuple[Path, Path]) -> None:
    a, _ = drives
    backup.add_target(imported, a)
    (drive,) = _connected(imported, a)
    backup.sync(imported, drive)
    # undo the import on the laptop: the files go back to the dump
    imp = imported.conn.execute("SELECT id FROM imports").fetchone()[0]
    res = undo_import(imported, imp)
    assert not res.errors, res.errors
    result = backup.sync(imported, drive)
    assert result.removed > 0
    lib_on_drive = [p for p in (drive.archive / "Library").rglob("*") if p.is_file()]
    assert lib_on_drive == []
    removed = [p for p in (drive.archive / REMOVED_DIR).rglob("*") if p.is_file()]
    assert len(removed) == result.removed
    # nothing was deleted, and a second removal of the same name does not overwrite
    rel = "Library/2019/2019-10/20191028_091500.jpg"
    (drive.archive / rel).parent.mkdir(parents=True, exist_ok=True)
    (drive.archive / rel).write_bytes(b"other")
    backup.sync(imported, drive)
    assert (drive.archive / REMOVED_DIR / "Library/2019/2019-10/20191028_091500_2.jpg").read_bytes() == b"other"


def test_sync_stops_when_drive_is_too_small(imported: Library, drives: tuple[Path, Path], monkeypatch) -> None:
    a, _ = drives
    backup.add_target(imported, a)
    (drive,) = _connected(imported, a)
    monkeypatch.setattr(backup, "free_space", lambda _p: 10)
    with pytest.raises(backup.NotEnoughSpace) as exc:
        backup.sync(imported, drive)
    assert exc.value.needed > 10 and exc.value.free == 10
    assert "more" in str(exc.value)
    assert not (drive.archive / "Library").exists()


def test_sync_can_stop_and_resume(imported: Library, drives: tuple[Path, Path]) -> None:
    a, _ = drives
    backup.add_target(imported, a)
    (drive,) = _connected(imported, a)
    calls = {"n": 0}

    def stop() -> bool:
        calls["n"] += 1
        return calls["n"] > 3

    first = backup.sync(imported, drive, should_stop=stop)
    assert first.stopped and 0 < first.copied < len(_items(imported))
    second = backup.sync(imported, drive)
    assert not second.stopped and first.copied + second.copied == len(_items(imported))


def test_verify_finds_damage_and_missing(imported: Library, drives: tuple[Path, Path]) -> None:
    a, _ = drives
    backup.add_target(imported, a)
    (drive,) = _connected(imported, a)
    backup.sync(imported, drive)
    items = _items(imported)
    good = backup.verify(imported, drive)
    assert (good.ok, good.missing, good.damaged) == (len(items), [], [])
    (drive.archive / items[0][1]).unlink()
    p = drive.archive / items[1][1]
    p.write_bytes(p.read_bytes()[:-1] + b"\x00")
    res = backup.verify(imported, drive)
    assert res.missing == [items[0][1]] and res.damaged == [items[1][1]]
    # both lose their "verified" record, so the next sync repairs them
    fixed = backup.sync(imported, drive)
    assert fixed.copied == 2
    assert backup.verify(imported, drive).ok == len(items)


def _sync_both(lib: Library, a: Path, b: Path, **kw) -> list[backup.SyncResult]:
    backup.add_target(lib, a)
    backup.add_target(lib, b)
    return [backup.sync(lib, d, **kw) for d in _connected(lib, a, b)]


def test_video_offloaded_only_after_both_drives_verified(imported: Library, drives: tuple[Path, Path]) -> None:
    a, b = drives
    backup.add_target(imported, a)
    backup.add_target(imported, b)
    da, db_ = _connected(imported, a, b)
    backup.sync(imported, da)
    videos = [r for r in _items(imported) if r[3] == "video"]
    assert videos
    # one drive is not enough
    assert backup.offload_candidates(imported.conn) == []
    result = backup.sync(imported, db_)
    assert result.offloaded == len(videos)
    for vid_id, rel, _sha1, _k in videos:
        assert not (imported.root / rel).exists()
        assert (a / ARCHIVE_DIR / rel).is_file() and (b / ARCHIVE_DIR / rel).is_file()
        assert imported.conn.execute("SELECT on_laptop FROM items WHERE id = ?", (vid_id,)).fetchone()[0] == 0
    # photos stay on the laptop
    for _id, rel, _s, kind in _items(imported):
        if kind != "video":
            assert (imported.root / rel).is_file()
    # the drive copies of the database know the video is offloaded (copied after offload)
    with closing(sqlite3.connect(b / ARCHIVE_DIR / "library.db")) as c:
        assert c.execute("SELECT COUNT(*) FROM items WHERE on_laptop = 0").fetchone()[0] == len(videos)


def test_offload_skips_video_changed_on_laptop(imported: Library, drives: tuple[Path, Path]) -> None:
    a, b = drives
    backup.add_target(imported, a)
    backup.add_target(imported, b)
    for d in _connected(imported, a, b):
        backup.sync(imported, d, offload=False)
    vid_id, rel, _s, _k = next(r for r in _items(imported) if r[3] == "video")
    path = imported.root / rel
    path.write_bytes(path.read_bytes() + b"x")
    res = backup.offload_videos(imported)
    assert path.is_file()
    assert any(rel in s for s in res.skipped)
    assert imported.conn.execute("SELECT on_laptop FROM items WHERE id = ?", (vid_id,)).fetchone()[0] == 1


def test_offloaded_video_is_played_from_a_connected_drive(imported: Library, drives: tuple[Path, Path]) -> None:
    a, b = drives
    _sync_both(imported, a, b)
    rel = next(r[1] for r in _items(imported) if r[3] == "video")
    assert backup.locate_on_drives(imported, rel, _connected(imported, a, b)) == a / ARCHIVE_DIR / rel
    assert backup.locate_on_drives(imported, rel, _connected(imported, b)) == b / ARCHIVE_DIR / rel
    assert backup.locate_on_drives(imported, rel, []) is None


def test_offloaded_video_missing_on_new_drive_is_reported(imported: Library, drives: tuple[Path, Path]) -> None:
    a, b = drives
    _sync_both(imported, a, b)
    rel = next(r[1] for r in _items(imported) if r[3] == "video")
    (b / ARCHIVE_DIR / rel).unlink()
    imported.conn.execute("DELETE FROM backup_files WHERE target_id = 2")
    imported.conn.commit()
    (db_,) = _connected(imported, b)
    res = backup.sync(imported, db_)
    assert any(rel in f for f in res.unavailable)


def test_undo_with_backups_and_offloaded_videos(imported: Library, drives: tuple[Path, Path]) -> None:
    a, b = drives
    _sync_both(imported, a, b)
    imp = imported.conn.execute("SELECT id FROM imports").fetchone()[0]
    res = undo_import(imported, imp)
    # photos go back; offloaded videos cannot, and the message says where they are
    assert res.restored > 0
    assert res.errors and all("backup drive" in e for e in res.errors)


def test_drive_status_warns_after_60_days(imported: Library, drives: tuple[Path, Path]) -> None:
    a, b = drives
    ta = backup.add_target(imported, a)
    backup.add_target(imported, b)
    now = datetime(2026, 6, 1, 12, 0)
    imported.conn.execute("UPDATE backup_targets SET last_sync_at = ? WHERE id = ?",
                          ((now - timedelta(days=61)).isoformat(), ta.id))
    imported.conn.commit()
    status = backup.drive_status(imported, _connected(imported, a), now=now)
    first, second = status
    assert first["label"] == "Drive A" and first["connected"] and first["stale"]
    assert first["lastSync"] == "61 days ago"
    assert not second["connected"] and second["lastSync"] == "Never synced" and second["stale"]
