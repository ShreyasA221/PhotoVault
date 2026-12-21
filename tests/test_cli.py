from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from photolib import cli
from tests.test_importer import snapshot

FLAGS = ["--no-exiftool"]


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str]:
    code = cli.main([*args, *FLAGS])
    return code, capsys.readouterr().out


def test_scan_is_a_dry_run(sample_dump: Path, library_root: Path, capsys) -> None:
    before = snapshot(sample_dump)
    code, out = run(capsys, "scan", str(sample_dump), "--library", str(library_root))
    assert code == 0
    assert "Files to import: 14" in out
    assert snapshot(sample_dump) == before


def test_scan_without_library(sample_dump: Path, capsys) -> None:
    code, out = run(capsys, "scan", str(sample_dump))
    assert code == 0 and "Files to import: 14" in out


def test_import_asks_first(sample_dump: Path, library_root: Path, capsys, monkeypatch) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    before = snapshot(sample_dump)
    code, out = run(capsys, "import", str(sample_dump), "--library", str(library_root))
    assert code == 1
    assert "Nothing moved" in out
    assert snapshot(sample_dump) == before


def test_import_list_and_undo(sample_dump: Path, library_root: Path, capsys) -> None:
    before = snapshot(sample_dump)
    code, out = run(capsys, "import", str(sample_dump), "--library", str(library_root), "--yes")
    assert code == 0, out
    assert "Moved 14 files" in out
    db = sqlite3.connect(library_root / ".photoapp/library.db")
    assert db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 14
    import_id = db.execute("SELECT id FROM imports").fetchone()[0]
    db.close()

    code, out = run(capsys, "imports", "--library", str(library_root))
    assert code == 0 and "done" in out

    code, out = run(capsys, "undo", str(import_id), "--library", str(library_root))
    assert code == 0, out
    assert snapshot(sample_dump) == before


def test_missing_dump_is_an_error(tmp_path: Path, capsys) -> None:
    code = cli.main(["scan", str(tmp_path / "nope"), *FLAGS])
    assert code == 2


def test_backup_commands(sample_dump: Path, library_root: Path, tmp_path: Path, capsys, monkeypatch) -> None:
    from photolib.core import backup

    lib = str(library_root)
    assert cli.main(["import", str(sample_dump), "--library", lib, "--yes", "--no-exiftool"]) == 0
    drive = tmp_path / "usb"
    drive.mkdir()
    monkeypatch.setattr(backup, "candidate_roots", lambda: [tmp_path / "nothing", drive])
    capsys.readouterr()
    assert cli.main(["backup", "sync", "--library", lib]) == 1
    assert "No backup drive" in capsys.readouterr().out
    assert cli.main(["backup", "add", str(drive), "--library", lib]) == 0
    assert "Drive A is a backup drive" in capsys.readouterr().out
    assert cli.main(["backup", "sync", "--library", lib]) == 0
    out = capsys.readouterr().out
    assert "copied 14" in out and "moved to _Removed 0" in out
    assert cli.main(["backup", "verify", "--library", lib, "--drive", "drive a"]) == 0
    assert "14 good, 0 missing, 0 damaged" in capsys.readouterr().out
    assert cli.main(["backup", "status", "--library", lib]) == 0
    out = capsys.readouterr().out
    assert "Drive A: plugged in" in out and "last sync Today" in out and "14 of 14" in out
