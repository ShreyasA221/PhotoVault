"""Run an import that is killed part-way (for tests/test_safety.py). Never run on real photos.

    python -m tests.kill_import <dump> <library> <point> <n>

``point`` says where the process dies, on the n-th file move (``os._exit``: no cleanup,
no ``finally``, no commit, like a power cut or Task Manager kill):

* ``before_move``  move logged, file not touched yet
* ``after_move``   file moved, database not yet told
* ``mid_copy``     cross-volume move, half the bytes copied
* ``after_copy``   cross-volume move, full copy written, source not yet removed
* ``slow``         no self-kill: each move takes 0.2 s so the test can kill the process itself
"""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta, timezone
from pathlib import Path

from photolib.core import fileops
from photolib.core.config import ImportConfig
from photolib.core.db import Library
from photolib.core.importer import execute_plan, plan_import

KILLED = 9


def main() -> None:
    dump, root, point, n = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], int(sys.argv[4])
    real_move, real_copy = fileops.move_file, fileops.copy_file
    calls = {"move": 0, "copy": 0}

    def move(src, dst, size, sha1=None):
        calls["move"] += 1
        hit = calls["move"] == n
        if point == "before_move" and hit:
            os._exit(KILLED)
        if point == "slow":
            time.sleep(0.2)
        real_move(src, dst, size, sha1)
        if point == "after_move" and hit:
            os._exit(KILLED)

    def copy(src, dst):
        calls["copy"] += 1
        hit = calls["copy"] == n
        if point == "mid_copy" and hit:
            data = fileops.long_path(src).read_bytes()
            with open(fileops.long_path(dst), "wb") as fh:
                fh.write(data[: max(1, len(data) // 2)])
            os._exit(KILLED)
        real_copy(src, dst)
        if point == "after_copy" and hit:
            os._exit(KILLED)

    fileops.move_file = move
    fileops.copy_file = copy
    if point in ("mid_copy", "after_copy"):
        fileops.same_volume = lambda a, b: False  # take the copy + verify + delete path

    cfg = ImportConfig(local_tz=timezone(timedelta(hours=5, minutes=30)), use_exiftool=False,
                       parallel_threshold=10**9)
    lib = Library.open(root)
    execute_plan(plan_import(dump, lib, cfg), lib, cfg)
    lib.close()


if __name__ == "__main__":
    main()
