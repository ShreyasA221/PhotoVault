"""SHA-1 hashing, in worker processes for large batches."""

from __future__ import annotations

import hashlib
from concurrent.futures import ProcessPoolExecutor
from collections.abc import Callable
from pathlib import Path

_BUF = 1 << 20


def sha1_file(path: Path | str) -> str:
    from photolib.core.fileops import long_path  # local: fileops imports this module

    h = hashlib.sha1()
    with open(long_path(path), "rb") as f:
        while chunk := f.read(_BUF):
            h.update(chunk)
    return h.hexdigest()


def hash_files(
    paths: list[Path], *, workers: int | None = None, parallel_threshold: int = 200,
    tick: Callable[[int, int], None] | None = None,
) -> dict[Path, str]:
    """SHA-1 of every file. ``tick(done, total)`` hears how far it has got."""
    out: dict[Path, str] = {}
    total = len(paths)
    if total < parallel_threshold:
        results = map(sha1_file, paths)
        for p, h in zip(paths, results):
            out[p] = h
            if tick:
                tick(len(out), total)
        return out
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for p, h in zip(paths, pool.map(sha1_file, paths, chunksize=4)):
            out[p] = h
            if tick:
                tick(len(out), total)
    return out
