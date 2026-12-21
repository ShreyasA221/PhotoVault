"""Milestone 1 command line.

    python -m photolib.cli scan <dump> [--library <root>]       dry-run report, moves nothing
    python -m photolib.cli import <dump> --library <root> [--yes]
    python -m photolib.cli undo <import_id> --library <root>
    python -m photolib.cli imports --library <root>             list past imports
"""

from __future__ import annotations

import argparse
import signal
import sys
import time
from pathlib import Path

from photolib.core.config import ImportConfig
from photolib.core.db import Library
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


class _open:
    def __init__(self, root: Path) -> None:
        self.lib = Library.open(root)

    def __enter__(self) -> Library:
        return self.lib

    def __exit__(self, *exc: object) -> None:
        self.lib.close()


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
    handlers = {"scan": _cmd_scan, "import": _cmd_import, "undo": _cmd_undo, "imports": _cmd_imports}
    return handlers[args.command](args)


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()  # worker processes in the frozen .exe
    sys.exit(main())
