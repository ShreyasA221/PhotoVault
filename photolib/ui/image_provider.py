"""Asynchronous image providers: ``image://thumb/<id>`` and ``image://full/<id>``.

Work runs on a QThreadPool so the grid keeps scrolling while thumbnails render;
rendered thumbnails are cached on disk under ``.photoapp/thumbs``.
"""

from __future__ import annotations

import itertools
import logging
import os
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable, Iterable
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, QThreadPool, Signal
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickAsyncImageProvider, QQuickImageResponse, QQuickTextureFactory

from photolib.core import thumbs
from photolib.core.config import APP_DIR

log = logging.getLogger(__name__)

MediaLookup = Callable[[int], "tuple[Path, str, str, bool] | None"]
FULL_MAX = 2560
MEMORY_CACHE_BYTES = 400 * 1024 * 1024  # about 1,500-2,000 grid thumbnails, ready to draw
_order = itertools.count()  # newer requests run first: the tiles on screen now


class ThumbMemory:
    """Thumbnails kept in RAM, ready to draw, most recently used kept; thread-safe."""

    def __init__(self, max_bytes: int = MEMORY_CACHE_BYTES) -> None:
        self.max_bytes = max_bytes
        self._images: OrderedDict[str, QImage] = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def get(self, key: str) -> QImage | None:
        with self._lock:
            img = self._images.get(key)
            if img is not None:
                self._images.move_to_end(key)
            return img

    def put(self, key: str, img: QImage) -> None:
        if img.isNull():
            return
        with self._lock:
            old = self._images.pop(key, None)
            if old is not None:
                self._bytes -= old.sizeInBytes()
            self._images[key] = img
            self._bytes += img.sizeInBytes()
            while self._bytes > self.max_bytes and len(self._images) > 1:
                _k, dropped = self._images.popitem(last=False)
                self._bytes -= dropped.sizeInBytes()

    @property
    def full(self) -> bool:
        return self._bytes >= self.max_bytes * 0.95

    def __len__(self) -> int:
        return len(self._images)

    def preload(self, files: Iterable[tuple[str, Path]]) -> threading.Thread:
        """Read cached thumbnails into memory on a background thread, in the order given
        (the timeline's, newest first), until the memory budget is used."""

        def run() -> None:
            for key, path in files:
                if self._stop.is_set() or self.full:
                    return
                if self.get(key) is None and path.exists():
                    self.put(key, _load_thumb(path))

        t = threading.Thread(target=run, name="thumb-preload", daemon=True)
        t.start()
        return t

    def stop(self) -> None:
        self._stop.set()


def _load_thumb(path: Path) -> QImage:
    img = QImage(str(path))
    # 3 bytes a pixel instead of 4: a quarter more thumbnails in the same memory
    return img.convertToFormat(QImage.Format.Format_RGB888) if not img.isNull() else img


def pil_to_qimage(img) -> QImage:
    img = img.convert("RGB")
    data = img.tobytes("raw", "RGB")
    return QImage(data, img.width, img.height, 3 * img.width, QImage.Format.Format_RGB888).copy()


class ThumbWarmer:
    """Makes the thumbnails the disk cache is missing, newest photos first, in the background,
    so every page (timeline, albums, print queue) shows them without waiting. A thumbnail asked
    for on screen is made by the provider meanwhile; this only fills in the rest."""

    def __init__(self, files: list[tuple[Path, str, str]], app_dir: Path, memory: ThumbMemory | None = None,
                 workers: int | None = None) -> None:
        self._stop = threading.Event()
        self._files = files
        self._app_dir = app_dir
        self._memory = memory
        # half the cores, 2 to 4: about 25 ms a 24 MP photo with 4 (6,000 photos in under 3 minutes)
        self._workers = workers or min(4, max(2, (os.cpu_count() or 4) // 2))
        self.made = 0
        self.thread = threading.Thread(target=self._run, name="thumb-warm", daemon=True)

    def start(self) -> ThumbWarmer:
        self.thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _one(self, item: tuple[Path, str, str]) -> None:
        if self._stop.is_set():
            return
        path, sha1, kind = item
        thumbs_dir = self._app_dir / "thumbs"
        if thumbs.thumb_path(thumbs_dir, sha1).exists():
            return
        try:
            out = thumbs.ensure_thumbnail(path, sha1, kind, thumbs_dir, previews_dir=self._app_dir / "previews")
        except Exception as exc:  # noqa: BLE001 - a bad file just gets no thumbnail
            log.debug("no thumbnail for %s: %s", path, exc)
            return
        if out:
            self.made += 1
            if self._memory is not None and not self._memory.full:
                self._memory.put(sha1, _load_thumb(out))

    def _run(self) -> None:
        # Pillow decodes outside the GIL, so threads help; the on-screen tiles keep the
        # provider's own threads
        with ThreadPoolExecutor(max_workers=self._workers, thread_name_prefix="thumb-warm") as pool:
            for _ in pool.map(self._one, self._files):
                if self._stop.is_set():
                    break


class _Signals(QObject):
    done = Signal(QImage)


class _Job(QRunnable):
    def __init__(self, work: Callable[[], QImage]) -> None:
        super().__init__()
        # Python owns this object (the response keeps a reference). With auto-delete on,
        # QThreadPool would also free it after run(): a double free, an intermittent crash.
        self.setAutoDelete(False)
        self.work = work
        self.signals = _Signals()

    def run(self) -> None:
        try:
            image = self.work()
        except Exception as exc:  # never let a bad file take the UI down
            log.debug("image job failed: %s", exc)
            image = QImage()
        self.signals.done.emit(image)


class _Response(QQuickImageResponse):
    def __init__(self, work: Callable[[], QImage], pool: QThreadPool) -> None:
        super().__init__()
        self._image = QImage()
        self._done = False
        self._pool = pool
        job = _Job(work)
        job.signals.done.connect(self._finish)
        self._job = job  # keep the signals object alive
        # Newest first: after a fast scroll the tiles now on screen load before the ones
        # scrolled past (whose requests Qt cancels, below).
        pool.start(job, next(_order) % 2_000_000_000)

    def _finish(self, image: QImage) -> None:
        if self._done:
            return
        self._done = True
        self._image = image
        self.finished.emit()

    def cancel(self) -> None:
        """The tile went away (scrolled past, view changed): drop the job if it has not
        started, so it never delays the tiles on screen. Qt still needs ``finished``."""
        if self._pool.tryTake(self._job):
            self._finish(QImage())

    def textureFactory(self) -> QQuickTextureFactory:
        return QQuickTextureFactory.textureFactoryForImage(self._image)


class _Provider(QQuickAsyncImageProvider):
    def __init__(self, lookup: MediaLookup, library_root: Path, pool: QThreadPool) -> None:
        super().__init__()
        self.lookup = lookup
        self.app_dir = library_root / APP_DIR
        self.pool = pool

    def _media(self, ident: str):
        try:
            return self.lookup(int(ident.split("?")[0]))
        except (ValueError, KeyError):
            return None

    def requestImageResponse(self, ident: str, requested: QSize) -> QQuickImageResponse:
        media = self._media(ident)
        return _Response(lambda: self.render(media, requested) if media else QImage(), self.pool)

    def render(self, media, requested: QSize) -> QImage:  # pragma: no cover - overridden
        raise NotImplementedError


class ThumbProvider(_Provider):
    """Thumbnails already in the disk cache are read on their own pool, so a tile scrolled back
    into view never waits behind thumbnails still being made or full-size viewer images."""

    def __init__(self, lookup: MediaLookup, library_root: Path, pool: QThreadPool,
                 cached_pool: QThreadPool | None = None) -> None:
        super().__init__(lookup, library_root, pool)
        self.cached_pool = cached_pool or pool
        self.memory = ThumbMemory()

    def requestImageResponse(self, ident: str, requested: QSize) -> QQuickImageResponse:
        media = self._media(ident)
        if not media:
            return _Response(QImage, self.cached_pool)
        sha1 = media[1]
        in_memory = self.memory.get(sha1)
        if in_memory is not None:
            return _Response(lambda: in_memory, self.cached_pool)
        cached = thumbs.thumb_path(self.app_dir / "thumbs", sha1)
        if cached.exists():
            return _Response(lambda: self._remember(sha1, _load_thumb(cached)), self.cached_pool)
        return _Response(lambda: self.render(media, requested), self.pool)

    def _remember(self, sha1: str, img: QImage) -> QImage:
        self.memory.put(sha1, img)
        return img

    def render(self, media, requested: QSize) -> QImage:
        path, sha1, kind = media
        out = thumbs.ensure_thumbnail(
            path, sha1, kind, self.app_dir / "thumbs", previews_dir=self.app_dir / "previews"
        )
        return self._remember(sha1, _load_thumb(out)) if out else QImage()


class FullImageProvider(_Provider):
    def render(self, media, requested: QSize) -> QImage:
        path, sha1, kind = media
        w = requested.width() if requested.width() > 0 else FULL_MAX
        h = requested.height() if requested.height() > 0 else FULL_MAX
        if kind == "video":  # videos show their poster frame
            poster = thumbs.poster_path(self.app_dir / "previews", sha1)
            if not poster.exists():
                poster = thumbs.ensure_poster(path, sha1, self.app_dir / "previews")
            return pil_to_qimage(thumbs.load_image(poster, (w, h))) if poster and poster.exists() else QImage()
        return pil_to_qimage(thumbs.load_image(path, (min(w, FULL_MAX), min(h, FULL_MAX))))


class ProviderPools:
    """The providers' worker pools: slow work (making thumbnails, full-size images) and
    reading cached thumbnails, kept apart so the grid never waits behind slow work."""

    def __init__(self) -> None:
        self.work = QThreadPool()
        self.work.setMaxThreadCount(max(2, QThreadPool.globalInstance().maxThreadCount() - 2))
        self.cached = QThreadPool()
        self.cached.setMaxThreadCount(4)
        self.memory: ThumbMemory | None = None
        self.warmer: ThumbWarmer | None = None

    def warm(self, files: list[tuple[Path, str, str]], app_dir: Path) -> ThumbWarmer:
        """Start making the missing thumbnails (see ThumbWarmer)."""
        if self.warmer is not None:
            self.warmer.stop()
        self.warmer = ThumbWarmer(files, app_dir, self.memory).start()
        return self.warmer

    def clear(self) -> None:
        if self.warmer is not None:
            self.warmer.stop()
        if self.memory is not None:
            self.memory.stop()
        self.work.clear()
        self.cached.clear()

    def waitForDone(self, msecs: int) -> bool:
        return self.work.waitForDone(msecs) & self.cached.waitForDone(msecs)


def install_providers(engine, lookup: MediaLookup, library_root: Path) -> ProviderPools:
    pools = ProviderPools()
    thumb = ThumbProvider(lookup, library_root, pools.work, pools.cached)
    pools.memory = thumb.memory
    engine.addImageProvider("thumb", thumb)
    engine.addImageProvider("full", FullImageProvider(lookup, library_root, pools.work))
    return pools
