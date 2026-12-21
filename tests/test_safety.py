"""Pre-production safety checks (CLAUDE.md §1): count check, kill mid-import, recovery edge cases.

Everything runs on generated sample files in a temp folder (rule 6).
"""

from __future__ import annotations

import os
import sqlite3
import stat
import subprocess
import sys
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

import pytest

from photolib.core import fileops, importer
from photolib.core.config import APP_DIR, ImportConfig
from photolib.core.db import Library
from photolib.core.hashing import sha1_file
from photolib.core.importer import execute_plan, plan_import, recover_pending
from tests.conftest import SAMPLE_DUPLICATES, SAMPLE_EXPECTED, SAMPLE_SIDECARS

REPO = Path(__file__).resolve().parents[1]
DUP_TARGET = "_Dump/_duplicates/" + next(iter(SAMPLE_DUPLICATES))
MOVES_IN_SAMPLE = len(SAMPLE_EXPECTED) + len(SAMPLE_SIDECARS) + len(SAMPLE_DUPLICATES)  # 16


def _contents(root: Path) -> Counter:
    """SHA-1 of every file under the library root except the app's own folder."""
    return Counter(sha1_file(p) for p in root.rglob("*") if p.is_file() and APP_DIR not in p.parts)


def _assert_clean_final_state(root: Path, before: Counter) -> None:
    # Nothing lost, nothing doubled, no leftover partial copies.
    assert _contents(root) == before
    for rel in [*SAMPLE_EXPECTED.values(), *SAMPLE_SIDECARS.values(), DUP_TARGET]:
        assert (root / rel).is_file(), rel
    with closing(sqlite3.connect(root / APP_DIR / "library.db")) as conn:
        assert conn.execute("SELECT COUNT(*) FROM moves WHERE moved_at IS NULL").fetchone()[0] == 0
        rels = [r[0] for r in conn.execute("SELECT rel_path FROM items")]
        assert sorted(rels) == sorted(SAMPLE_EXPECTED.values())
        assert conn.execute("SELECT status FROM imports").fetchall() == [("done",)]


def _resume(root: Path, dump: Path, cfg: ImportConfig) -> importer.ImportResult:
    lib = Library.open(root)
    try:
        recover_pending(lib)
        return execute_plan(plan_import(dump, lib, cfg), lib, cfg)
    finally:
        lib.close()


# ------------------------------------------------------------------ count check


def test_count_check_after_a_clean_import(sample_dump: Path, library_root: Path, cfg: ImportConfig) -> None:
    with closing(Library.open(library_root)) as lib:
        result = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    chk = result.check
    assert chk is not None and chk.ok, chk
    assert (chk.found, chk.imported, chk.duplicates, chk.left_in_dump) == (15, 14, 1, 0)
    assert not result.errors


def test_count_check_accounts_for_files_that_could_not_move(
        sample_dump: Path, library_root: Path, cfg: ImportConfig, monkeypatch) -> None:
    real = fileops.move_file

    def refuse_goa(src, dst, size, sha1=None):
        if "Goa" in str(src):
            raise fileops.MoveError("disk said no")
        real(src, dst, size, sha1)

    monkeypatch.setattr(fileops, "move_file", refuse_goa)
    with closing(Library.open(library_root)) as lib:
        result = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    chk = result.check
    assert chk.ok and chk.left_in_dump == 2 and chk.imported == 12
    assert sum("disk said no" in e for e in result.errors) == 2


def test_count_check_catches_a_lost_file(
        sample_dump: Path, library_root: Path, cfg: ImportConfig, monkeypatch, tmp_path: Path) -> None:
    """A (simulated) bug that makes a file vanish must not pass silently."""
    real = fileops.move_file
    elsewhere = tmp_path / "vanished"
    elsewhere.mkdir()

    def lose_beach(src, dst, size, sha1=None):
        if Path(src).name == "beach.jpg":
            os.replace(fileops.long_path(src), elsewhere / "beach.jpg")  # neither library nor dump
            return
        real(src, dst, size, sha1)

    monkeypatch.setattr(fileops, "move_file", lose_beach)
    with closing(Library.open(library_root)) as lib:
        result = execute_plan(plan_import(sample_dump, lib, cfg), lib, cfg)
    assert not result.check.ok
    assert any("COUNT CHECK" in e and "20191001_000000.jpg" in e for e in result.errors)


# ------------------------------------------------------------------ kill mid-import


def _run_killed(dump: Path, root: Path, point: str, n: int) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "tests.kill_import", str(dump), str(root), point, str(n)],
                          cwd=REPO, capture_output=True, text=True, timeout=120)


@pytest.mark.parametrize(("point", "n"), [
    ("before_move", 1), ("before_move", 8),
    ("after_move", 1), ("after_move", 8), ("after_move", 15), ("after_move", MOVES_IN_SAMPLE),
    ("mid_copy", 3), ("mid_copy", MOVES_IN_SAMPLE),
    ("after_copy", 3),
])
def test_killed_import_resumes_without_losing_a_file(
        sample_dump: Path, library_root: Path, cfg: ImportConfig, point: str, n: int) -> None:
    Library.open(library_root).close()
    before = _contents(library_root)
    proc = _run_killed(sample_dump, library_root, point, n)
    assert proc.returncode == 9, proc.stderr  # it really died part-way
    result = _resume(library_root, sample_dump, cfg)
    assert result.status == "done" and result.check.ok, (result.errors, result.check)
    _assert_clean_final_state(library_root, before)


def test_import_killed_from_outside_resumes(sample_dump: Path, library_root: Path, cfg: ImportConfig) -> None:
    """A real kill (TerminateProcess) at whatever point the import happens to be."""
    Library.open(library_root).close()
    before = _contents(library_root)
    proc = subprocess.Popen([sys.executable, "-m", "tests.kill_import", str(sample_dump), str(library_root),
                             "slow", "0"], cwd=REPO)
    db = (library_root / APP_DIR / "library.db").as_uri() + "?mode=ro"
    try:
        end = time.monotonic() + 60
        moved = 0
        while time.monotonic() < end and proc.poll() is None:
            try:
                with closing(sqlite3.connect(db, uri=True, timeout=1)) as conn:
                    moved = conn.execute("SELECT COUNT(*) FROM moves WHERE moved_at IS NOT NULL").fetchone()[0]
            except sqlite3.OperationalError:
                pass
            if moved >= 4:
                break
            time.sleep(0.05)
        assert proc.poll() is None, "the import finished before it could be killed"
        proc.kill()
    finally:
        proc.wait(30)
    assert 4 <= moved < MOVES_IN_SAMPLE
    result = _resume(library_root, sample_dump, cfg)
    assert result.status == "done" and result.check.ok, (result.errors, result.check)
    _assert_clean_final_state(library_root, before)


# ------------------------------------------------------------------ fixes found by the audit


def test_recovery_never_deletes_a_file_it_did_not_write(library_root: Path, tmp_path: Path) -> None:
    """An in-flight move whose target name holds someone else's file: leave both alone."""
    src = tmp_path / "dump" / "a.jpg"
    src.parent.mkdir()
    src.write_bytes(b"the photo being imported")
    dst = library_root / "Library" / "2020" / "2020-01" / "20200101_000000.jpg"
    dst.parent.mkdir(parents=True)
    dst.write_bytes(b"a different photo already there")
    with closing(Library.open(library_root)) as lib:
        imp = lib.conn.execute("INSERT INTO imports(started_at, dump_path, file_count, status) "
                               "VALUES ('x', ?, 0, 'running')", (str(src.parent),)).lastrowid
        lib.conn.execute("INSERT INTO moves(import_id, from_path, to_path, sha1) VALUES (?, ?, ?, ?)",
                         (imp, str(src), str(dst), sha1_file(src)))
        lib.conn.commit()
        actions = recover_pending(lib)
    assert dst.read_bytes() == b"a different photo already there" and src.is_file()
    assert any("CHECK BY HAND" in a for a in actions)


def test_recovery_removes_its_own_unfinished_copy(library_root: Path, tmp_path: Path) -> None:
    src = tmp_path / "dump" / "a.jpg"
    src.parent.mkdir()
    src.write_bytes(b"0123456789" * 1000)
    dst = library_root / "Library" / "x.jpg"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(src.read_bytes()[:4000])  # half-written copy
    with closing(Library.open(library_root)) as lib:
        imp = lib.conn.execute("INSERT INTO imports(started_at, dump_path, file_count, status) "
                               "VALUES ('x', ?, 0, 'running')", (str(src.parent),)).lastrowid
        lib.conn.execute("INSERT INTO moves(import_id, from_path, to_path, sha1) VALUES (?, ?, ?, ?)",
                         (imp, str(src), str(dst), sha1_file(src)))
        lib.conn.commit()
        recover_pending(lib)
    assert not dst.exists() and src.is_file()


def test_cross_volume_move_keeps_one_copy_when_the_source_cannot_be_removed(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(fileops, "same_volume", lambda a, b: False)
    src = tmp_path / "a" / "photo.jpg"
    src.parent.mkdir()
    src.write_bytes(b"photo bytes")
    os.chmod(src, stat.S_IREAD)  # read-only: Windows refuses to delete it
    dst = tmp_path / "b" / "photo.jpg"
    try:
        if sys.platform != "win32":
            pytest.skip("read-only files can be deleted outside Windows")
        with pytest.raises(OSError):
            fileops.move_file(src, dst, src.stat().st_size, sha1_file(src))
        assert src.is_file() and not dst.exists()
    finally:
        os.chmod(src, stat.S_IWRITE | stat.S_IREAD)


def test_duplicate_that_changed_after_the_scan_stays_in_the_dump(
        sample_dump: Path, library_root: Path, cfg: ImportConfig) -> None:
    dup = sample_dump / next(iter(SAMPLE_DUPLICATES))
    with closing(Library.open(library_root)) as lib:
        plan = plan_import(sample_dump, lib, cfg)
        data = bytearray(dup.read_bytes())
        data[-3] ^= 0xFF  # edited after the scan, same size
        dup.write_bytes(bytes(data))
        result = execute_plan(plan, lib, cfg)
    assert dup.is_file() and not (library_root / DUP_TARGET).exists()
    assert any("changed since the scan" in e for e in result.errors)
    assert result.check.ok and result.check.left_in_dump == 1
