"""Application composition root.

``ApplicationContext`` owns every long-lived service, wires settings changes to
engine refreshes, and coordinates orderly shutdown. The UI receives one fully
constructed context and never creates services itself.
"""

from __future__ import annotations

import logging
import os
import platform
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, qVersion

from ytdl_studio.core.config import APP_NAME, APP_VERSION
from ytdl_studio.core.events import EventBus
from ytdl_studio.database.database import Database
from ytdl_studio.database.repositories.downloads import DownloadRepository
from ytdl_studio.database.repositories.settings import SettingsRepository
from ytdl_studio.downloads.download_manager import DownloadManager
from ytdl_studio.engine.metadata_extractor import MetadataExtractor
from ytdl_studio.engine.process_manager import ProcessManager
from ytdl_studio.engine.yt_dlp_manager import YtDlpManager
from ytdl_studio.services.cli_runner import CliRunner
from ytdl_studio.services.cookie_service import CookieService
from ytdl_studio.services.export_service import ExportService
from ytdl_studio.services.ffmpeg_service import FFmpegService
from ytdl_studio.services.settings_service import SettingsService
from ytdl_studio.services.thumbnail_service import ThumbnailService
from ytdl_studio.services.update_service import UpdateService, YTDlp_RELEASES_PAGE
from ytdl_studio.utils.logging_setup import (
    configure_logging,
    get_log_path,
    set_log_level,
)
from ytdl_studio.utils.paths import AppPaths

logger = logging.getLogger(__name__)


def _restrict_permissions(path: Path, mode: int) -> None:
    """Best-effort owner-only permissions for private application data."""

    if os.name != "posix":
        return
    try:
        if path.exists():
            os.chmod(path, mode)
    except OSError:
        pass


class ApplicationContext(QObject):
    """Fully wired service graph for one running application instance."""

    def __init__(self, paths: AppPaths | None = None, *, console_logging: bool = False, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.paths = (paths or AppPaths.resolve())
        self.paths.ensure()
        _restrict_permissions(self.paths.data_dir, 0o700)
        _restrict_permissions(self.paths.log_dir, 0o700)
        _restrict_permissions(self.paths.cache_dir, 0o700)
        try:
            self.paths.download_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

        configure_logging(self.paths.log_dir, level="INFO", console=console_logging)
        logger.info("Starting %s %s", APP_NAME, APP_VERSION, extra={"event": "app.start"})

        self.database = Database(self.paths.database_path)
        for suffix in ("", "-wal", "-shm"):
            _restrict_permissions(Path(str(self.paths.database_path) + suffix), 0o600)
        self.settings_repo = SettingsRepository(self.database)
        self.download_repo = DownloadRepository(self.database)
        self.settings = SettingsService(self.settings_repo, self.paths.download_dir, self)
        set_log_level(self.settings.get_str("logging.level", "INFO"))

        self.events = EventBus(self)
        self.process_manager = ProcessManager(self)
        self.ytdlp = YtDlpManager(self.process_manager, self.settings.get_str("engine.ytdlp_path"), self)
        self.ffmpeg = FFmpegService(self.process_manager, self)
        self.cookies = CookieService()
        self.metadata_extractor = MetadataExtractor(self.process_manager, self.ytdlp, self)
        self.downloads = DownloadManager(
            self.download_repo, self.process_manager, self.ytdlp, self.metadata_extractor,
            self.settings, self.ffmpeg, self.cookies, self.events, self,
        )
        self.export_service = ExportService()
        self.thumbnails = ThumbnailService(self.paths.thumbnail_dir, self)
        self.updates = UpdateService(self)
        self.cli_runner = CliRunner(self.process_manager, self.ytdlp, self)

        self._started = False
        self._shutdown = False
        self._update_prompted = False
        self._connect_signals()

    # -------------------------------------------------------------- connections
    def _connect_signals(self) -> None:
        self.settings.changed.connect(self._on_setting_changed)
        self.ytdlp.changed.connect(self._on_engine_changed)
        self.ffmpeg.changed.connect(self._on_engine_changed)
        self.ytdlp.update_finished.connect(self._on_ytdlp_update_finished)
        self.metadata_extractor.started.connect(lambda rid, url: self.events.metadata_state.emit(rid, "started"))
        self.metadata_extractor.finished.connect(lambda rid, meta: self.events.metadata_state.emit(rid, "finished"))
        self.metadata_extractor.failed.connect(lambda rid, err: self.events.metadata_state.emit(rid, "failed"))
        self.thumbnails.ready.connect(self.events.thumbnail_ready.emit)
        self.cli_runner.output.connect(self.events.cli_output.emit)
        self.cli_runner.finished.connect(self.events.cli_finished.emit)
        self.updates.ytdlp_update_available.connect(self._on_update_available)

    def _on_engine_changed(self) -> None:
        self.events.engine_changed.emit()

    def _on_setting_changed(self, key: str) -> None:
        if key == "logging.level":
            set_log_level(self.settings.get_str("logging.level", "INFO"))
        elif key == "engine.ytdlp_path":
            self.ytdlp.set_configured_path(self.settings.get_str("engine.ytdlp_path"))
            self.metadata_extractor.clear_cache()
        elif key in {"engine.ffmpeg_path", "engine.ffprobe_path"}:
            self.ffmpeg.refresh(
                self.settings.get_str("engine.ffmpeg_path"),
                self.settings.get_str("engine.ffprobe_path"),
            )
        elif key == "advanced.values":
            # Network, authentication, cookie, and extractor settings affect
            # which formats are visible; cached inspections may be stale.
            self.metadata_extractor.clear_cache()
        elif key == "engine.ignore_config":
            self.metadata_extractor.clear_cache()
        elif key == "download.directory":
            directory = Path(self.settings.get_str("download.directory")).expanduser()
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                self.events.notification.emit("warning", "Download folder unavailable", f"{directory}: {exc}")
        self.events.settings_changed.emit(key)

    # ------------------------------------------------------------------ startup
    def start(self) -> None:
        """Kick off background detection, queue processing, and update checks."""

        if self._started or self._shutdown:
            return
        self._started = True
        self.refresh_engines()
        self.downloads.start()
        if self.settings.get_bool("updates.check_on_startup", True):
            QTimer.singleShot(1500, self.check_for_updates)

    def refresh_engines(self) -> None:
        self.ytdlp.refresh_configured(self.settings.get_str("engine.ytdlp_path"))
        self.ffmpeg.refresh(
            self.settings.get_str("engine.ffmpeg_path"),
            self.settings.get_str("engine.ffprobe_path"),
        )

    def check_for_updates(self) -> None:
        if self.ytdlp.info.available and self.ytdlp.version:
            self.updates.check_for_ytdlp_update(self.ytdlp.version)

    def _on_update_available(self, current: str, latest: str, url: str) -> None:
        if self._update_prompted:
            return
        self._update_prompted = True
        if self.settings.get_bool("updates.auto_update_ytdlp", False):
            self.events.notification.emit("info", "Updating yt-dlp", f"Installing yt-dlp {latest}…")
            if not self.ytdlp.self_update():
                self.events.notification.emit("warning", "Update did not start", "yt-dlp is already updating or unavailable.")
        else:
            self.events.notification.emit(
                "info", "yt-dlp update available",
                f"yt-dlp {latest} is available (installed: {current}). Update it from Settings → Dependencies.",
            )

    def _on_ytdlp_update_finished(self, success: bool, message: str) -> None:
        if success:
            self.events.notification.emit("success", "yt-dlp updated", "The latest yt-dlp is now active.")
        else:
            self.events.notification.emit("error", "yt-dlp update failed", message[:240] or "See the log for details.")

    # --------------------------------------------------------- metadata helpers
    def start_metadata_extraction(self, url: str, *, force_refresh: bool = False) -> str | None:
        """Start an async metadata inspection using current network/auth settings.

        Completed inspections are cached per URL for a short period unless
        ``force_refresh`` is set, avoiding repeated yt-dlp calls while a user
        edits output options.
        """

        context = self.downloads.build_context()
        return self.metadata_extractor.extract(url, context, force_refresh=force_refresh)

    # --------------------------------------------------------------- diagnostics
    def diagnostics(self) -> dict[str, Any]:
        ytdlp = self.ytdlp.info
        ffmpeg = self.ffmpeg.info
        db_size = 0
        try:
            db_size = self.paths.database_path.stat().st_size if self.paths.database_path.exists() else 0
        except OSError:
            pass
        stats = self.downloads.stats()
        log_path = get_log_path()
        return {
            "application": f"{APP_NAME} {APP_VERSION}",
            "python": sys.version.split()[0],
            "qt": qVersion(),
            "platform": platform.platform(),
            "data_dir": str(self.paths.data_dir),
            "cache_dir": str(self.paths.cache_dir),
            "log_file": str(log_path) if log_path else "",
            "database": str(self.paths.database_path),
            "database_bytes": db_size,
            "ytdlp_version": ytdlp.version,
            "ytdlp_path": str(ytdlp.path) if ytdlp.path else "",
            "ytdlp_source": ytdlp.source_label,
            "ytdlp_help_options": len(ytdlp.help_catalog.options),
            "ytdlp_help_categories": len(ytdlp.help_catalog.categories),
            "ffmpeg_version": ffmpeg.ffmpeg_version,
            "ffmpeg_path": str(ffmpeg.ffmpeg_path) if ffmpeg.ffmpeg_path else "",
            "ffprobe_version": ffmpeg.ffprobe_version,
            "ffmpeg_available": ffmpeg.available,
            "downloads_total": stats.total,
            "downloads_active": stats.active,
            "downloads_completed": stats.completed,
            "downloads_failed": stats.failed,
            "downloads_queued": stats.pending,
        }

    def diagnostics_text(self) -> str:
        lines = [f"{key}: {value}" for key, value in self.diagnostics().items()]
        lines.append(f"yt-dlp releases: {YTDlp_RELEASES_PAGE}")
        return "\n".join(lines)

    # ----------------------------------------------------------------- shutdown
    def shutdown(self) -> None:
        if self._shutdown:
            return
        self._shutdown = True
        logger.info("Shutting down", extra={"event": "app.shutdown"})
        try:
            self.metadata_extractor.cancel_all()
            self.cli_runner.shutdown()
            self.downloads.shutdown(grace_ms=1800)
            self.process_manager.terminate_all(grace_ms=500)
        except Exception:  # pragma: no cover - best effort during exit
            logger.exception("Error while stopping background processes")
        try:
            self.database.dispose()
        except Exception:  # pragma: no cover
            logger.exception("Error while closing the database")
