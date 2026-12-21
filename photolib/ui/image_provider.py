"""Asynchronous image providers: ``image://thumb/<id>`` and ``image://full/<id>``.

Work runs on a QThreadPool so the grid keeps scrolling while thumbnails render;
rendered thumbnails are cached on disk under ``.photoapp/thumbs``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, QThreadPool, Signal
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickAsyncImageProvider, QQuickImageResponse, QQuickTextureFactory

from photolib.core import thumbs
from photolib.core.config import APP_DIR

log = logging.getLogger(__name__)

MediaLookup = Callable[[int], "tuple[Path, str, str, bool] | None"]
FULL_MAX = 2560


def pil_to_qimage(img) -> QImage:
    img = img.convert("RGB")
    data = img.tobytes("raw", "RGB")
    return QImage(data, img.width, img.height, 3 * img.width, QImage.Format.Format_RGB888).copy()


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
        job = _Job(work)
        job.signals.done.connect(self._finish)
        self._job = job  # keep the signals object alive
        pool.start(job)

    def _finish(self, image: QImage) -> None:
        self._image = image
        self.finished.emit()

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

    def requestImageResponse(self, ident: str, requested: QSize) -> QQuickImageResponse:
        media = self._media(ident)
        if not media:
            return _Response(QImage, self.cached_pool)
        cached = thumbs.thumb_path(self.app_dir / "thumbs", media[1])
        if cached.exists():
            return _Response(lambda: QImage(str(cached)), self.cached_pool)
        return _Response(lambda: self.render(media, requested), self.pool)

    def render(self, media, requested: QSize) -> QImage:
        path, sha1, kind = media
        out = thumbs.ensure_thumbnail(
            path, sha1, kind, self.app_dir / "thumbs", previews_dir=self.app_dir / "previews"
        )
        return QImage(str(out)) if out else QImage()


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
        self.cached.setMaxThreadCount(2)

    def clear(self) -> None:
        self.work.clear()
        self.cached.clear()

    def waitForDone(self, msecs: int) -> bool:
        return self.work.waitForDone(msecs) & self.cached.waitForDone(msecs)


def install_providers(engine, lookup: MediaLookup, library_root: Path) -> ProviderPools:
    pools = ProviderPools()
    engine.addImageProvider("thumb", ThumbProvider(lookup, library_root, pools.work, pools.cached))
    engine.addImageProvider("full", FullImageProvider(lookup, library_root, pools.work))
    return pools
