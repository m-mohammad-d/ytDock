"""Update checks against official yt-dlp GitHub releases."""

from __future__ import annotations

import json
import logging

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from ytdl_studio.core.config import APP_NAME, APP_VERSION
from ytdl_studio.engine.version_manager import is_newer_version

logger = logging.getLogger(__name__)

YTDlp_RELEASES_API = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
YTDlp_RELEASES_PAGE = "https://github.com/yt-dlp/yt-dlp/releases"


class UpdateService(QObject):
    """Asynchronous, read-only update checks. Nothing is downloaded here."""

    check_finished = Signal(bool, str)                    # success, message
    ytdlp_update_available = Signal(str, str, str)        # current, latest, release url

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._nam = QNetworkAccessManager(self)
        self._reply: QNetworkReply | None = None
        self.latest_version = ""
        self.latest_url = YTDlp_RELEASES_PAGE
        self.release_notes = ""

    def check_for_ytdlp_update(self, current_version: str) -> None:
        if self._reply is not None:
            self._reply.abort()
            self._reply.deleteLater()
            self._reply = None
        request = QNetworkRequest(QUrl(YTDlp_RELEASES_API))
        request.setRawHeader(b"User-Agent", f"{APP_NAME}/{APP_VERSION}".encode("ascii", "ignore"))
        request.setRawHeader(b"Accept", b"application/vnd.github+json")
        request.setTransferTimeout(15000)
        reply = self._nam.get(request)
        self._reply = reply
        reply.finished.connect(lambda r=reply: self._on_reply(r, current_version))

    def _on_reply(self, reply: QNetworkReply, current_version: str) -> None:
        if reply is not self._reply:
            reply.deleteLater()
            return
        self._reply = None
        error = reply.error()
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        body = bytes(reply.readAll()).decode("utf-8", errors="replace")
        reply.deleteLater()
        if error != QNetworkReply.NetworkError.NoError:
            message = f"Could not check for yt-dlp updates: {reply.errorString()}"
            logger.info("Update check failed: %s", reply.errorString())
            self.check_finished.emit(False, message)
            return
        if status and int(status) >= 400:
            self.check_finished.emit(False, f"Update server returned HTTP {status}.")
            return
        try:
            data = json.loads(body)
            tag = str(data.get("tag_name") or "").strip()
            url = str(data.get("html_url") or YTDlp_RELEASES_PAGE)
            notes = str(data.get("body") or "")
        except (ValueError, TypeError, AttributeError):
            self.check_finished.emit(False, "The update server returned an unexpected response.")
            return
        if not tag:
            self.check_finished.emit(False, "The update server did not report a release version.")
            return
        self.latest_version = tag
        self.latest_url = url
        self.release_notes = notes
        if current_version and is_newer_version(tag, current_version):
            logger.info("yt-dlp update available: installed %s, latest %s", current_version, tag)
            self.ytdlp_update_available.emit(current_version, tag, url)
            self.check_finished.emit(True, f"yt-dlp {tag} is available (installed: {current_version}).")
        else:
            self.check_finished.emit(True, f"yt-dlp {current_version or 'is not installed'} is up to date (latest: {tag}).")
