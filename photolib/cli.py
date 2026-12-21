"""Milestone 1 command line.

    python -m photolib.cli scan <dump> [--library <root>]       dry-run report, moves nothing
    python -m photolib.cli import <dump> --library <root> [--yes]
    python -m photolib.cli undo <import_id> --library <root>
    python -m photolib.cli imports --library <root>             list past imports

    python -m photolib.cli backup add <drive or folder> --library <root> [--label NAME]
    python -m photolib.cli backup status --library <root>
    python -m photolib.cli backup sync --library <root> [--drive NAME]
    python -m photolib.cli backup verify --library <root> [--drive NAME]
"""

from __future__ import annotations

import argparse
import signal
import sys
import time
from pathlib import Path

from photolib.core import backup
from photolib.core.config import ImportConfig
from photolib.core.db import Library, OldLayout, ReadOnlyLibrary
from photolib.core.lock import LibraryBusy, LibraryLock
from photolib.core.importer import (
    execute_plan,
    format_report,
    plan_import,
    recover_pending,
    undo_import,
)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="photolib", description="Photo library import tool")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--no-exiftool", action="store_true", help="use the built-in metadata readers only")
        sp.add_argument("--workers", type=int, default=None, help="worker processes for hashing")

    s = sub.add_parser("scan", help="dry run: report what an import would do")
    s.add_argument("dump", type=Path)
    s.add_argument("--library", type=Path, help="library root (to check for duplicates and name clashes)")
    common(s)

    i = sub.add_parser("import", help="show the report, then move files into the library")
    i.add_argument("dump", type=Path)
    i.add_argument("--library", type=Path, required=True)
    i.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    common(i)

    u = sub.add_parser("undo", help="move every file of an import back to the dump")
    u.add_argument("import_id", type=int)
    u.add_argument("--library", type=Path, required=True)
    common(u)

    ls = sub.add_parser("imports", help="list imports")
    ls.add_argument("--library", type=Path, required=True)
    common(ls)

    b = sub.add_parser("backup", help="backup drives: add, status, sync, verify")
    bsub = b.add_subparsers(dest="action", required=True)
    ba = bsub.add_parser("add", help="make a drive (or a folder on it) a backup target")
    ba.add_argument("location", type=Path)
    ba.add_argument("--label")
    bsub.add_parser("status", help="known drives, last sync, which are plugged in")
    bs = bsub.add_parser("sync", help="copy what is missing to every plugged-in drive, verify each copy")
    bs.add_argument("--drive", help="only this drive (its name)")
    bv = bsub.add_parser("verify", help="re-hash every file on the plugged-in drives")
    bv.add_argument("--drive", help="only this drive (its name)")
    for sp in (ba, bsub.choices["status"], bs, bv):
        sp.add_argument("--library", type=Path, required=True)
    return p


def _config(args: argparse.Namespace) -> ImportConfig:
    return ImportConfig(use_exiftool=not args.no_exiftool, workers=args.workers)


def _recover(lib: Library) -> None:
    for action in recover_pending(lib):
        print(f"Recovered unfinished move: {action}")


class _Progress:
    def __init__(self) -> None:
        self.last = 0.0

    def __call__(self, done: int, total: int, path: str) -> None:
        now = time.monotonic()
        if now - self.last >= 1 or done == total:
            self.last = now
            print(f"\r  {done}/{total}  {path[-60:]:<60}", end="", flush=True)


def _cmd_scan(args: argparse.Namespace) -> int:
    cfg = _config(args)
    if args.library:
        with _open(args.library) as lib:
            _recover(lib)
            print(format_report(plan_import(args.dump, lib, cfg)))
    else:
        print(format_report(plan_import(args.dump, None, cfg)))
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    cfg = _config(args)
    with _open(args.library) as lib:
        _recover(lib)
        plan = plan_import(args.dump, lib, cfg)
        print(format_report(plan))
        print()
        n = len(plan.items) + len(plan.duplicates)
        if n == 0:
            print("Nothing to import.")
            return 0
        if not args.yes:
            answer = input(f"Move {len(plan.items)} files into {lib.library_dir}? [y/N] ")
            if answer.strip().lower() not in ("y", "yes"):
                print("Nothing moved.")
                return 1
        print("Moving (Ctrl+C pauses after the current file; run the same command again to resume)...")
        stop = {"requested": False}

        def on_ctrl_c(signum: int, frame: object) -> None:
            if stop["requested"]:  # second Ctrl+C: stop now; recover_pending settles it next run
                raise KeyboardInterrupt
            stop["requested"] = True
            print("\nPausing after the current file...", flush=True)

        previous = signal.signal(signal.SIGINT, on_ctrl_c)
        try:
            result = execute_plan(plan, lib, cfg, should_stop=lambda: stop["requested"], progress=_Progress())
        except KeyboardInterrupt:
            print("\nStopped. Run the same command again to resume.")
            return 130
        finally:
            signal.signal(signal.SIGINT, previous)
        print()
        print(f"Import {result.import_id}: {result.status}. Moved {result.moved} files, "
              f"{result.duplicates_moved} duplicates set aside.")
        chk = result.check
        if chk is not None:
            verdict = "OK" if chk.ok else "PROBLEMS"
            print(f"Count check {verdict}: {chk.found} planned = {chk.imported} imported + "
                  f"{chk.duplicates} duplicates set aside + {chk.left_in_dump} left in the dump")
        for err in result.errors:
            print(f"  ERROR {err}")
        return 0 if not result.errors else 1


def _cmd_undo(args: argparse.Namespace) -> int:
    with _open(args.library) as lib:
        _recover(lib)
        result = undo_import(lib, args.import_id)
        print(f"Moved {result.restored} files back.")
        for err in result.errors:
            print(f"  ERROR {err}")
        return 0 if not result.errors else 1


def _cmd_imports(args: argparse.Namespace) -> int:
    with _open(args.library) as lib:
        rows = lib.conn.execute(
            "SELECT id, started_at, finished_at, status, file_count, dump_path FROM imports ORDER BY id"
        ).fetchall()
        if not rows:
            print("No imports yet.")
        for r in rows:
            print(f"{r[0]:>4}  {r[1]}  {r[3]:<16} {r[4]:>7} files  {r[5]}")
        return 0


def _pick_drives(lib: Library, name: str | None) -> list[backup.ConnectedDrive]:
    drives = backup.find_connected(lib)
    if name:
        drives = [d for d in drives if d.target.label.casefold() == name.casefold()]
    if not drives:
        print("No backup drive is plugged in." if not name else f"Drive {name!r} is not plugged in.")
    return drives


def _cmd_backup(args: argparse.Namespace) -> int:
    with _open(args.library) as lib:
        if args.action == "add":
            try:
                t = backup.add_target(lib, args.location, args.label)
            except (backup.BackupError, OSError) as exc:
                print(f"ERROR {exc}")
                return 1
            print(f"{t.label} is a backup drive (id {t.uuid}).")
            return 0
        if args.action == "status":
            status = backup.drive_status(lib, backup.find_connected(lib))
            if not status:
                print("No backup drives yet. Add one with: backup add <drive>")
            for d in status:
                where = f"plugged in at {d['path']}" if d["connected"] else "not plugged in"
                warn = "  (over 60 days: sync soon)" if d["stale"] else ""
                print(f"{d['label']}: {where}; last sync {d['lastSync']}{warn}; "
                      f"{d['copies']} of {d['total']} items verified")
            return 0
        drives = _pick_drives(lib, args.drive)
        if not drives:
            return 1
        code = 0
        stop = {"requested": False}

        def on_ctrl_c(signum: int, frame: object) -> None:
            if stop["requested"]:
                raise KeyboardInterrupt
            stop["requested"] = True
            print("\nStopping after the current file...", flush=True)

        previous = signal.signal(signal.SIGINT, on_ctrl_c)
        try:
            for d in drives:
                if args.action == "sync":
                    print(f"Syncing {d.target.label} ({d.archive})...")
                    try:
                        r = backup.sync(lib, d, should_stop=lambda: stop["requested"], progress=_Progress())
                    except backup.NotEnoughSpace as exc:
                        print(f"ERROR {exc}")
                        code = 1
                        continue
                    print()
                    print(f"  copied {r.copied} ({backup.human_size(r.bytes_copied)}), already there {r.adopted}, "
                          f"moved to Removed {r.removed}"
                          + ("  [stopped; run again to continue]" if r.stopped else ""))
                    for line in r.failed:
                        print(f"  ERROR {line}")
                    code |= bool(r.failed or r.stopped)
                else:
                    print(f"Verifying {d.target.label} ({d.archive})...")
                    v = backup.verify(lib, d, should_stop=lambda: stop["requested"], progress=_Progress())
                    print()
                    print(f"  {v.ok} good, {len(v.missing)} missing, {len(v.damaged)} damaged"
                          + ("  [stopped]" if v.stopped else ""))
                    for rel in v.missing:
                        print(f"  MISSING {rel}")
                    for rel in v.damaged:
                        print(f"  DAMAGED {rel}")
                    if v.missing or v.damaged:
                        print("  Run backup sync to copy them again.")
                        code = 1
                if stop["requested"]:
                    break
        except KeyboardInterrupt:
            print("\nStopped.")
            return 130
        finally:
            signal.signal(signal.SIGINT, previous)
        return code


class _open:
    """Open the library for one command, holding its lock (one program at a time)."""

    def __init__(self, root: Path) -> None:
        self.lock = LibraryLock(root).acquire()
        try:
            self.lib = Library.open(root)
        except BaseException:
            self.lock.release()
            raise

    def __enter__(self) -> Library:
        return self.lib

    def __exit__(self, *exc: object) -> None:
        self.lib.close()
        self.lock.release()


def _utf8_output() -> None:
    """Marathi folder names must print even when output is redirected (cp1252 pipes)."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    _utf8_output()
    args = _parser().parse_args(argv)
    if getattr(args, "dump", None) is not None and not args.dump.is_dir():
        print(f"Not a folder: {args.dump}", file=sys.stderr)
        return 2
    handlers = {"scan": _cmd_scan, "import": _cmd_import, "undo": _cmd_undo, "imports": _cmd_imports,
                "backup": _cmd_backup}
    try:
        return handlers[args.command](args)
    except LibraryBusy as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 3
    except (ReadOnlyLibrary, OldLayout) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()  # worker processes in the frozen .exe
    sys.exit(main())
