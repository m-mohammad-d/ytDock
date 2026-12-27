"""Offline desktop smoke test with representative metadata and queue states."""

import os
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.downloads.models import DownloadOptions, DownloadStatus, DownloadTask
from ytdl_studio.engine.metadata_extractor import MediaMetadata
from ytdl_studio.ui.main_window import MainWindow
from ytdl_studio.ui.theme import ThemeManager


class DesktopTest(unittest.TestCase):
    def test_preview_queue_history(self):
        with (
            tempfile.TemporaryDirectory() as root,
            patch.dict(
                os.environ,
                HOME=root,
                YTDL_STUDIO_DATA_DIR=root,
                QT_QPA_PLATFORM="offscreen",
            ),
        ):
            qt = QApplication.instance() or QApplication([])
            context = ApplicationContext()
            theme = ThemeManager(qt, cache_dir=context.paths.cache_dir)
            window = MainWindow(context, theme)
            try:
                window.resize(800, 560)
                window.show()
                for width, height in [
                    (1280, 720),
                    (1366, 768),
                    (1600, 900),
                    (1920, 1080),
                    (800, 560),
                ]:
                    window.resize(width, height)
                    for key, host in window._hosts.items():
                        window.navigate(key)
                        qt.processEvents()
                        self.assertIs(window.stack.currentWidget(), host)
                        self.assertEqual(
                            host.horizontalScrollBar().maximum(), 0, (width, key)
                        )
                window.navigate("dashboard")
                downloads, completed = window.dashboard_page, window.completed_page
                form = downloads.composer
                url = "https://example.org/ocean.mp4"
                form.url.setText(url)
                form.request = "preview"
                form.ready(
                    "preview",
                    MediaMetadata.from_ytdlp(
                        {
                            "title": "Wildlife of the Pacific Coast",
                            "uploader": "Field Notes",
                            "duration": 345,
                            "formats": [{"ext": "mp4"}],
                        },
                        url,
                    ),
                )
                self.assertEqual(form.kind.currentText(), "Video")
                self.assertTrue(form.submit.isEnabled())
                context.downloads._preflight(
                    DownloadOptions(format_selector="best"), {"fixup": "detect_or_warn"}
                )
                task = DownloadTask(
                    "sample",
                    url,
                    "Wildlife of the Pacific Coast",
                    DownloadStatus.DOWNLOADING,
                    DownloadOptions(),
                    progress=47,
                    downloaded_bytes=47000000,
                    total_bytes=100000000,
                    speed=1100000,
                    eta=48,
                )
                context.downloads._tasks[task.id] = task
                context.events.download_added.emit(task)
                self.assertEqual(downloads.rows[task.id].bar.value(), 47)
                done = task.with_changes(status=DownloadStatus.COMPLETED)
                context.downloads._tasks[task.id] = done
                context.events.download_updated.emit(done)
                window.navigate("completed")
                self.assertFalse(downloads.rows)
                self.assertIn(task.id, completed.rows)
                completed.search.setText("Arctic")
                qt.processEvents()
                self.assertTrue(completed.no_match.isVisible())
                window.navigate("settings")
                context.settings.set("ui.theme", "light")
                self.assertEqual(theme.name, "light")
            finally:
                window.close()
                context.downloads._tasks.clear()
                context.shutdown()
