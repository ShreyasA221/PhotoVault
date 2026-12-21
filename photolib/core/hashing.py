"""SHA-1 hashing, in worker processes for large batches."""

from __future__ import annotations

import hashlib
from concurrent.futures import ProcessPoolExecutor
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
    paths: list[Path], *, workers: int | None = None, parallel_threshold: int = 200
) -> dict[Path, str]:
    if len(paths) < parallel_threshold:
        return {p: sha1_file(p) for p in paths}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return dict(zip(paths, pool.map(sha1_file, paths, chunksize=8)))
