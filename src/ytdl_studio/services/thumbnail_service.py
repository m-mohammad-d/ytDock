"""Asynchronous, disk-cached thumbnail fetching."""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from ytdl_studio.core.config import APP_NAME, APP_VERSION

logger = logging.getLogger(__name__)

_MAX_THUMBNAIL_BYTES = 12 * 1024 * 1024
_ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "gif", "bmp"}
_CONTENT_TYPE_EXT = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
    "image/bmp": "bmp",
}


class ThumbnailService(QObject):
    """Downloads thumbnails off the UI thread and caches them on disk.

    Only HTTP(S) URLs are fetched, responses are size-limited and validated as
    images, and the cache filename is a content-independent hash of the URL.
    """

    ready = Signal(str, str)   # cache key, local file path
    failed = Signal(str)       # cache key

    def __init__(self, cache_dir: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._cache_dir = cache_dir
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._nam = QNetworkAccessManager(self)
        self._pending: dict[str, list[QNetworkReply]] = {}
        self._last_error: dict[str, str] = {}

    @staticmethod
    def key_for(url: str) -> str:
        return hashlib.sha256(url.encode("utf-8", errors="replace")).hexdigest()[:32]

    def cached_path(self, cache_key: str) -> Path | None:
        for path in self._cache_dir.glob(f"{cache_key}.*"):
            if path.is_file() and path.stat().st_size > 0:
                return path
        return None

    def request(self, url: str) -> str | None:
        """Request a thumbnail. Returns cache key, or None for an invalid URL."""

        candidate = (url or "").strip()
        if not candidate:
            return None
        try:
            parts = urlsplit(candidate)
        except ValueError:
            return None
        if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
            return None
        key = self.key_for(candidate)
        if self.cached_path(key) is not None:
            return key
        if key in self._pending:
            return key
        request = QNetworkRequest(QUrl(candidate))
        request.setRawHeader(
            b"User-Agent",
            f"{APP_NAME}/{APP_VERSION} (thumbnail cache)".encode("ascii", "ignore"),
        )
        request.setTransferTimeout(15000)
        reply = self._nam.get(request)
        self._pending[key] = [reply]
        reply.finished.connect(lambda k=key, r=reply: self._on_finished(k, r))
        return key

    def is_loading(self, cache_key: str) -> bool:
        return cache_key in self._pending

    def last_error(self, cache_key: str) -> str:
        return self._last_error.get(cache_key, "")

    def _on_finished(self, key: str, reply: QNetworkReply) -> None:
        self._pending.pop(key, None)
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self._last_error[key] = reply.errorString()
                self.failed.emit(key)
                return
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            if status and int(status) >= 400:
                self._last_error[key] = f"HTTP {status}"
                self.failed.emit(key)
                return
            data = bytes(reply.readAll())
            if not data or len(data) > _MAX_THUMBNAIL_BYTES:
                self._last_error[key] = "Thumbnail response was empty or too large."
                self.failed.emit(key)
                return
            content_type = ""
            raw_type = reply.header(QNetworkRequest.KnownHeaders.ContentTypeHeader)
            if raw_type:
                content_type = str(raw_type).split(";", 1)[0].strip().lower()
            extension = _CONTENT_TYPE_EXT.get(content_type)
            if extension is None:
                # Fall back to magic bytes rather than trusting the URL suffix.
                if data.startswith(b"\x89PNG\r\n\x1a\n"):
                    extension = "png"
                elif data.startswith(b"\xff\xd8\xff"):
                    extension = "jpg"
                elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                    extension = "webp"
                elif data[:6] in (b"GIF87a", b"GIF89a"):
                    extension = "gif"
                else:
                    self._last_error[key] = "Response was not a recognised image."
                    self.failed.emit(key)
                    return
            target = self._cache_dir / f"{key}.{extension}"
            fd, temp_name = tempfile.mkstemp(prefix=f".{key}-", dir=str(self._cache_dir))
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                os.replace(temp_name, target)
            except Exception:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
                raise
            self._last_error.pop(key, None)
            self.ready.emit(key, str(target))
        except (OSError, RuntimeError, ValueError) as exc:  # pragma: no cover - network/disk edge cases
            logger.debug("Thumbnail fetch failed: %s", exc)
            self._last_error[key] = str(exc)
            self.failed.emit(key)
        finally:
            reply.deleteLater()
