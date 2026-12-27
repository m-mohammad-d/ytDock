"""UI integration tests for dynamic format discovery and selection."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.downloads.models import DownloadOptions
from ytdl_studio.engine.error_classifier import classify_error
from ytdl_studio.engine.metadata_extractor import MediaMetadata
from ytdl_studio.engine.version_manager import YtDlpInfo
from ytdl_studio.services.ffmpeg_service import FFmpegInfo
from ytdl_studio.ui.pages.downloads import Composer
from ytdl_studio.ui.pages.new_download import NewDownloadPage
from ytdl_studio.ui.theme import ThemeManager

URL_A = "https://example.org/watch?v=first"
URL_B = "https://example.org/watch?v=second"


def _formats() -> list[dict[str, object]]:
    return [
        {
            "format_id": "137",
            "ext": "mp4",
            "width": 1920,
            "height": 1080,
            "fps": 60,
            "vcodec": "avc1.64002a",
            "acodec": "none",
            "vbr": 5000,
            "filesize": 100 * 1024 * 1024,
            "dynamic_range": "HDR10",
        },
        {
            "format_id": "247",
            "ext": "webm",
            "width": 1280,
            "height": 720,
            "fps": 30,
            "vcodec": "vp9",
            "acodec": "none",
            "vbr": 2500,
            "filesize": 40 * 1024 * 1024,
        },
        {
            "format_id": "22",
            "ext": "mp4",
            "width": 1280,
            "height": 720,
            "fps": 30,
            "vcodec": "avc1.64001f",
            "acodec": "mp4a.40.2",
            "tbr": 1500,
            "filesize": 25 * 1024 * 1024,
        },
        {
            "format_id": "140",
            "ext": "m4a",
            "vcodec": "none",
            "acodec": "mp4a.40.2",
            "abr": 128,
            "filesize": 2 * 1024 * 1024,
        },
        {
            "format_id": "251",
            "ext": "webm",
            "vcodec": "none",
            "acodec": "opus",
            "abr": 160,
            "filesize": 3 * 1024 * 1024,
        },
    ]


def _metadata(url: str, formats: list[dict[str, object]] | None = None, **extra) -> MediaMetadata:
    payload: dict[str, object] = {
        "id": "demo",
        "title": "Demo title",
        "extractor": "Generic",
        "extractor_key": "Generic",
        "duration": 61,
        "formats": _formats() if formats is None else formats,
    }
    payload.update(extra)
    return MediaMetadata.from_ytdlp(payload, url)


class Harness:
    def __init__(self, context: ApplicationContext) -> None:
        self.context = context
        self.requests: list[tuple[str, str, bool]] = []
        self.cancelled: list[str] = []
        self.notifications: list[tuple[str, str, str]] = []
        self._counter = 0
        context.events.notification.connect(
            lambda level, title, message: self.notifications.append((level, title, message))
        )
        extractor = context.metadata_extractor
        original_cancel = extractor.cancel

        def fake_extract(url, build_context, *, timeout_ms=120_000, force_refresh=False):
            del build_context, timeout_ms
            self._counter += 1
            request_id = f"req-{self._counter}"
            self.requests.append((request_id, url, bool(force_refresh)))
            return request_id

        def fake_cancel(request_id: str) -> None:
            self.cancelled.append(request_id)
            original_cancel(request_id)

        extractor.extract = fake_extract  # type: ignore[method-assign]
        extractor.cancel = fake_cancel  # type: ignore[method-assign]

    def finish(self, index: int, metadata: MediaMetadata) -> None:
        request_id = self.requests[index][0]
        self.context.metadata_extractor.finished.emit(request_id, metadata)

    def fail(self, index: int, error) -> None:
        request_id = self.requests[index][0]
        self.context.metadata_extractor.failed.emit(request_id, error)


@pytest.fixture
def context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qtbot):
    del qtbot
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("YTDL_STUDIO_DATA_DIR", str(tmp_path / "data"))
    app = ApplicationContext()
    app.ytdlp.set_info_for_testing(
        YtDlpInfo(
            path=Path("/fake/yt-dlp"),
            version="2026.01.01",
            source="configured",
            available=True,
            executable=True,
        )
    )
    app.ffmpeg.set_info_for_testing(
        FFmpegInfo(
            ffmpeg_path=Path("/fake/ffmpeg"),
            ffprobe_path=Path("/fake/ffprobe"),
            ffmpeg_version="7.0",
            ffprobe_version="7.0",
            available=True,
            ffprobe_available=True,
            source="configured",
            audio_encoders=frozenset({"mp3", "m4a", "opus", "flac"}),
        )
    )
    yield app
    app.downloads._tasks.clear()
    app.shutdown()


@pytest.fixture
def page(context: ApplicationContext, qtbot):
    del qtbot
    qt = QApplication.instance() or QApplication([])
    theme = ThemeManager(qt, cache_dir=context.paths.cache_dir)
    widget = NewDownloadPage(context, theme)
    yield widget
    widget.close()
    widget.deleteLater()


@pytest.fixture
def composer(context: ApplicationContext, qtbot):
    del qtbot
    qt = QApplication.instance() or QApplication([])
    theme = ThemeManager(qt, cache_dir=context.paths.cache_dir)
    widget = Composer(context, theme)
    yield widget
    widget.close()
    widget.deleteLater()


def _start_inspection(page: NewDownloadPage, harness: Harness, url: str, qtbot) -> None:
    page.url_edit.setPlainText(url)
    qtbot.waitUntil(lambda: len(harness.requests) >= 1, timeout=2000)
    assert harness.requests[-1][1] == url


def test_new_download_builds_dynamic_options_and_shows_metadata(page, context, qtbot):
    harness = Harness(context)
    _start_inspection(page, harness, URL_A, qtbot)
    assert page._inspect_request_id == "req-1"
    assert not page.quality_loading.isHidden()
    harness.finish(0, _metadata(URL_A))

    assert page._catalog.available_heights == (1080, 720)
    assert set(page._quality_buttons) == {"best", "height:1080", "height:720", "audio"}
    assert "height:2160" not in page._quality_buttons
    assert page.resolution_container.isHidden() is False
    button_1080 = page._quality_buttons["height:1080"].text()
    assert button_1080.startswith("1080p\n")
    assert "60 FPS" in button_1080
    assert "H.264" in button_1080
    assert "100.0 MB" in button_1080
    audio_text = page._quality_buttons["audio"].text()
    assert audio_text.startswith("Audio only\n")
    assert "Opus" in audio_text
    # Concrete formats (including both 720p variants) are available under Other.
    other_keys = {
        page.other_format_combo.itemData(i)
        for i in range(1, page.other_format_combo.count())
    }
    assert {"format:137", "format:247", "format:22", "format:140", "format:251"} <= other_keys
    detail_labels = [
        page.other_format_combo.itemText(i)
        for i in range(1, page.other_format_combo.count())
    ]
    assert any("VP9" in text and "30 FPS" in text for text in detail_labels)

    # Selecting a resolution updates the selector and summary.
    page._quality_buttons["height:720"].click()
    assert page._quality_key == "height:720"
    assert page._current_selector().startswith("bv*[height<=720]+ba")
    assert "720p" in page.quality_summary.text()

    # Refresh preserves the selection when the resolution still exists.
    page._inspect(force_refresh=True)
    assert harness.requests[-1][2] is True
    harness.finish(1, _metadata(URL_A))
    assert page._quality_key == "height:720"
    assert page._quality_fallback_message == ""

    # If the selected format disappears, fall back to Best available and notify.
    reduced = [fmt for fmt in _formats() if fmt.get("height") != 720]
    page._inspect(force_refresh=True)
    harness.finish(2, _metadata(URL_A, reduced))
    assert page._quality_key == "best"
    assert "720p" in page._quality_fallback_message
    assert "Best Available" in page._quality_fallback_message
    assert "720p" in page.action_status.text()
    assert any("Quality selection updated" in item[1] for item in harness.notifications)


def test_new_download_url_change_cancels_and_ignores_stale_result(page, context, qtbot):
    harness = Harness(context)
    _start_inspection(page, harness, URL_A, qtbot)
    assert page._inspect_request_id == "req-1"

    page.url_edit.setPlainText(URL_B)
    assert harness.cancelled == ["req-1"]
    assert page._inspect_request_id is None
    # A late result from the old request must not populate the page.
    harness.finish(0, _metadata(URL_A))
    assert page._metadata is None
    assert page.meta_content.isHidden()

    qtbot.waitUntil(lambda: len(harness.requests) >= 2, timeout=2000)
    assert harness.requests[-1][1] == URL_B
    harness.finish(1, _metadata(URL_B, formats=[{"format_id": "18", "height": 360, "vcodec": "avc1", "acodec": "mp4a"}]))
    assert page._metadata is not None
    assert page._metadata.request_url == URL_B
    assert page._catalog.available_heights == (360,)
    assert set(page._quality_buttons) == {"best", "height:360", "audio"}


def test_new_download_error_retry_no_formats_and_playlist(page, context, qtbot):
    harness = Harness(context)
    _start_inspection(page, harness, URL_A, qtbot)
    error = classify_error(
        "ERROR: [youtube] abc: Private video. Sign in if you've been granted access"
    )
    harness.fail(0, error)
    assert not page.quality_error_panel.isHidden()
    primary = f"{page.quality_error_title.text()} {page.quality_error_message.text()}"
    assert "Sign-in required" in primary
    assert "ERROR:" not in primary
    assert "ERROR:" in page.meta_error_detail.text()
    assert page.meta_error_detail.isHidden()
    page.meta_details_button.click()
    assert not page.meta_error_detail.isHidden()

    # Retry forces fresh extraction and readable no-formats state.
    page._retry_inspect()
    assert harness.requests[-1][2] is True
    harness.finish(1, _metadata(URL_A, formats=[]))
    assert "No formats available" in page.quality_error_title.text()
    assert page._catalog.is_empty

    # Playlist inspection with flat entries keeps Best available usable.
    page._retry_inspect()
    playlist = MediaMetadata.from_ytdlp(
        {
            "_type": "playlist",
            "title": "Example playlist",
            "entries": [
                {"id": "a", "title": "One", "url": "https://example.org/watch?v=a"},
                {"id": "b", "title": "Two", "url": "https://example.org/watch?v=b"},
            ],
        },
        URL_A,
    )
    harness.finish(2, playlist)
    assert page._metadata is not None and page._metadata.is_playlist
    assert page._quality_key == "best"
    assert "best" in page._quality_buttons
    assert page._current_selector() == "bv*+ba/b"
    assert "Playlist detected" in page.quality_source_label.text()


def test_new_download_audio_only_and_missing_audio_modes(page, context, qtbot):
    harness = Harness(context)
    _start_inspection(page, harness, URL_A, qtbot)
    harness.finish(0, _metadata(URL_A))
    # Manually toggling audio-only selects the audio option and uses ba/b.
    page.audio_only_check.setChecked(True)
    assert page._quality_key == "audio"
    assert page._current_selector() == "ba/b"
    options = page._collect_options()
    assert options.audio_only is True
    assert options.format_selector == "ba/b"
    page.audio_only_check.setChecked(False)
    assert page._quality_key == "best"

    # Video-only source never exposes Audio only and marks the warning.
    page._inspect(force_refresh=True)
    video_only = [
        {
            "format_id": "137",
            "height": 1080,
            "fps": 60,
            "vcodec": "avc1",
            "acodec": "none",
            "filesize": 90 * 1024 * 1024,
        }
    ]
    harness.finish(1, _metadata(URL_A, video_only))
    assert "audio" not in page._quality_buttons
    assert page._catalog.audio_choice is None
    assert not page.audio_only_check.isEnabled()
    assert "No audio stream" in page.quality_warning.text()


def test_new_download_without_ffmpeg_avoids_merging_selectors(page, context, qtbot):
    harness = Harness(context)
    _start_inspection(page, harness, URL_A, qtbot)
    context.ffmpeg.set_info_for_testing(
        FFmpegInfo(available=False, error="FFmpeg not found")
    )
    harness.finish(0, _metadata(URL_A))
    page._quality_buttons["height:1080"].click()
    selector = page._current_selector()
    assert "+" not in selector
    assert selector.startswith("b[height<=1080]/bv*[height<=1080]")
    assert "This selection needs FFmpeg" in page.quality_warning.text()


def test_new_download_playlist_detection_with_aspect_kept_after_ffmpeg_change(page, context, qtbot):
    """Re-rendering after FFmpeg changes preserves a valid selection."""

    harness = Harness(context)
    _start_inspection(page, harness, URL_A, qtbot)
    harness.finish(0, _metadata(URL_A))
    page._quality_buttons["height:1080"].click()
    context.ffmpeg.set_info_for_testing(
        FFmpegInfo(available=False)
    )
    assert page._quality_key == "height:1080"
    assert page._current_selector().startswith("b[height<=1080]/bv*[height<=1080]")


def test_composer_uses_shared_dynamic_catalog_and_cancels_stale(composer, context, qtbot):
    harness = Harness(context)
    composer.url.setText(URL_A)
    composer.inspect()
    assert composer.request == "req-1"
    harness.finish(0, _metadata(URL_A))
    assert composer.meta is not None
    assert composer.request is None
    assert composer.preview.isHidden() is False

    items = [
        (composer.quality.itemData(i), composer.quality.itemText(i))
        for i in range(composer.quality.count())
    ]
    keys = {key for key, _ in items}
    assert "best" in keys
    assert "height:1080" in keys
    assert "height:720" in keys
    assert "height:360" not in keys
    text_1080 = dict(items)["height:1080"]
    assert "1080p" in text_1080 and "H.264" in text_1080 and "100.0 MB" in text_1080
    # Audio-only concrete formats are not offered in the video quality list.
    assert "format:140" not in keys
    index = composer.quality.findData("height:720")
    composer.quality.setCurrentIndex(index)
    composer._on_quality_changed()
    assert composer._current_selector().startswith("bv*[height<=720]+ba")
    opts = DownloadOptions(format_selector=composer._current_selector())
    assert opts.format_selector.startswith("bv*[height<=720]+ba")

    # URL changes cancel an in-flight request, and its late result is ignored.
    composer.inspect()
    assert composer.request == "req-2"
    composer.url.setText(URL_B)
    assert harness.cancelled == ["req-2"]
    harness.finish(1, _metadata(URL_A))  # stale id, ignored
    assert composer.meta is None
    composer.inspect()
    assert composer.request == "req-3"
    harness.finish(2, _metadata(URL_B))
    assert composer.meta is not None
    assert composer.meta.request_url == URL_B

    # Audio mode uses dynamic audio formats and the shared audio selector.
    composer.kind.setCurrentText("Audio")
    assert composer.quality.itemData(0) == "best"
    assert composer._current_selector() == "ba/b"
    composer.kind.setCurrentText("Video")
    assert composer._current_selector() == "bv*+ba/b"
