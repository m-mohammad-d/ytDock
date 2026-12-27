"""Local HTTP integration, no third-party content or internet required."""

import functools
import http.server
import os
import shutil
import threading
from pathlib import Path

import pytest

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.core.exceptions import ValidationError
from ytdl_studio.downloads.models import DownloadOptions, DownloadStatus
from ytdl_studio.ui.main_window import MainWindow
from ytdl_studio.ui.theme import ThemeManager
from ytdl_studio.utils.paths import AppPaths


@pytest.mark.integration
@pytest.mark.skipif(
    os.getenv("YTDL_STUDIO_INTEGRATION") != "1" or not shutil.which("yt-dlp"),
    reason="Requires opt-in and yt-dlp",
)
def test_transfer_restart(qapp, qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    paths = AppPaths(tmp_path / "data", tmp_path / "cache", tmp_path / "downloads")
    source = tmp_path / "source"
    source.mkdir()
    data = b"\0\0\0\x18ftypisom" + bytes(65536)
    (source / "ocean.mp4").write_bytes(data)
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(source)),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    app = ApplicationContext(paths)
    theme = ThemeManager(qapp, cache_dir=paths.cache_dir)
    window = MainWindow(app, theme)
    try:
        with pytest.raises(ValidationError):
            app.settings.set("advanced.extra_args", "--password private")
        app.settings.set("updates.check_on_startup", False)
        app.settings.set("download.max_concurrent", 2)
        window.show()
        app.start()
        qtbot.waitUntil(lambda: app.ytdlp.info.available, timeout=15000)
        exits = []
        app.cli_runner.finished.connect(lambda code, status: exits.append(code))
        app.cli_runner.run("--version")
        qtbot.waitUntil(lambda: bool(exits), timeout=10000)
        assert exits == [0]
        form = window.dashboard_page.composer
        form.url.setText(f"http://127.0.0.1:{server.server_port}/ocean.mp4")
        form.analyze.click()
        qtbot.waitUntil(lambda: form.meta is not None, timeout=15000)
        assert form.submit.isEnabled()
        form.submit.click()
        qtbot.waitUntil(lambda: bool(window.completed_page.rows), timeout=20000)
        task = app.downloads.all_tasks()[0]
        assert Path(task.primary_output).read_bytes() == data
        for name in ("reef", "shore", "sky"):
            (source / f"{name}.mp4").write_bytes(data)
        urls = [
            f"http://127.0.0.1:{server.server_port}/{name}.mp4"
            for name in ("reef", "shore", "sky")
        ]
        manager = app.downloads
        first, second, third = manager.enqueue(
            urls, DownloadOptions(format_selector="best")
        )
        qtbot.waitUntil(lambda: len(manager.active_tasks()) == 2, timeout=5000)
        assert len(manager.pending_tasks()) == 1
        if app.process_manager.supports_pause:
            qtbot.waitUntil(
                lambda: (
                    app.process_manager.get(f"download:{first.id}").process_id() > 0
                ),
                timeout=5000,
            )
            assert manager.pause_task(first.id)[0]
            assert manager.get_task(first.id).status == DownloadStatus.PAUSED
            assert manager.resume_task(first.id)[0]
        assert manager.cancel_task(second.id)
        qtbot.waitUntil(
            lambda: all(
                manager.get_task(t.id).status.is_terminal
                for t in (first, second, third)
            ),
            timeout=30000,
        )
        assert manager.get_task(second.id).status == DownloadStatus.CANCELLED
        for item in (first, third):
            assert Path(manager.get_task(item.id).primary_output).read_bytes() == data
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
        window.close()
        app.shutdown()
    reopened = ApplicationContext(paths)
    try:
        assert reopened.settings.get_int("download.max_concurrent") == 2
        assert (
            reopened.downloads.get_task(task.id).primary_output == task.primary_output
        )
        assert reopened.downloads.delete_history(task.id)[0]
        assert Path(task.primary_output).read_bytes() == data
    finally:
        reopened.shutdown()


@pytest.mark.integration
@pytest.mark.skipif(
    os.getenv("YTDL_STUDIO_INTEGRATION") != "1"
    or not all(shutil.which(exe) for exe in ("yt-dlp", "ffmpeg")),
    reason="Requires opt-in, yt-dlp and FFmpeg",
)
def test_audio_conversion(qapp, qtbot, tmp_path, monkeypatch):
    import subprocess

    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    paths = AppPaths(tmp_path / "data", tmp_path / "cache", tmp_path / "downloads")
    src = tmp_path / "silence.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=160x90:r=10",
            "-f",
            "lavfi",
            "-i",
            "anullsrc",
            "-t",
            "1",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            str(src),
        ],
        check=True,
        timeout=10,
    )
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        functools.partial(
            http.server.SimpleHTTPRequestHandler, directory=str(tmp_path)
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    app = ApplicationContext(paths)
    try:
        app.settings.set("updates.check_on_startup", False)
        app.start()
        qtbot.waitUntil(
            lambda: app.ytdlp.info.available and app.ffmpeg.info.available,
            timeout=15000,
        )
        options = DownloadOptions(
            format_selector="bestaudio/best", audio_only=True, audio_format="mp3"
        )
        task = app.downloads.enqueue(
            [f"http://127.0.0.1:{server.server_port}/silence.mp4"], options
        )[0]
        qtbot.waitUntil(
            lambda: app.downloads.get_task(task.id).status.is_terminal, timeout=35000
        )
        result = app.downloads.get_task(task.id)
        assert result.status == DownloadStatus.COMPLETED, result.error
        assert result.primary_output.endswith(".mp3")
        subprocess.run(
            ["ffmpeg", "-v", "error", "-i", result.primary_output, "-f", "null", "-"],
            check=True,
            timeout=10,
        )
    finally:
        app.shutdown()
        server.shutdown()
        server.server_close()
        thread.join()
