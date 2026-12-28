"""Regression tests for card action callbacks receiving Qt's checked flag."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

import ytdl_studio.ui.dialogs as dialogs_module
import ytdl_studio.ui.pages.history as history_module
import ytdl_studio.ui.pages.library as library_module
from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.downloads.models import (
    DownloadItem,
    DownloadOptions,
    DownloadStatus,
    DownloadTask,
)
from ytdl_studio.engine.metadata_extractor import MediaMetadata
from ytdl_studio.services.export_service import ExportService
from ytdl_studio.ui.pages.history import HistoryPage
from ytdl_studio.ui.pages.library import (
    LibraryPage,
    MediaCard,
    PlaylistGroupWidget,
    collection_kind_for_task,
    expand_library_tasks,
)
from ytdl_studio.ui.theme import ThemeManager


@pytest.fixture
def context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, qtbot):
    del qtbot
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("YTDL_STUDIO_DATA_DIR", str(tmp_path / "data"))
    app = ApplicationContext()
    yield app
    app.downloads._tasks.clear()
    app.shutdown()


@pytest.fixture
def theme(context: ApplicationContext):
    qt = QApplication.instance() or QApplication([])
    return ThemeManager(qt, cache_dir=context.paths.cache_dir)


def _completed_task(tmp_path: Path, *, with_file: bool = True) -> DownloadTask:
    output = tmp_path / "video.mp4"
    if with_file:
        output.write_bytes(b"video")
    return DownloadTask(
        "task-1",
        "https://example.org/video",
        "Sample video",
        DownloadStatus.COMPLETED,
        DownloadOptions(output_dir=str(tmp_path)),
        output_paths=(str(output),) if with_file else (),
        output_dir=str(tmp_path),
    )


def test_library_card_buttons_do_not_pass_checked_flag_as_task(
    context: ApplicationContext, theme: ThemeManager, tmp_path: Path, monkeypatch
):
    page = LibraryPage(context, theme)
    task = _completed_task(tmp_path)
    page._tasks = [task]
    page._columns = 1
    page._rebuild_grid()

    opened: list[str] = []
    folders: list[str] = []
    details: list[str] = []
    monkeypatch.setattr(
        library_module, "open_local_path",
        lambda path: (opened.append(path) or (True, "")),
    )
    monkeypatch.setattr(
        library_module, "open_containing_folder",
        lambda path: (folders.append(path) or (True, "")),
    )
    page.details_requested.connect(details.append)

    card = page.grid.itemAt(0).widget()
    assert card is not None
    card_buttons = card.findChildren(QPushButton)
    buttons = {button.toolTip(): button for button in card_buttons if button.toolTip()}
    next(button for button in card_buttons if button.text() == "Open").click()
    buttons["Open containing folder"].click()
    buttons["Details & log"].click()
    assert opened == [task.primary_output]
    assert folders == [task.primary_output]
    assert details == [task.id]
    page.close()
    page.deleteLater()


def test_history_action_buttons_do_not_pass_checked_flag_as_task(
    context: ApplicationContext, theme: ThemeManager, tmp_path: Path, monkeypatch
):
    page = HistoryPage(context, theme)
    task = _completed_task(tmp_path, with_file=False)

    folders: list[str] = []
    copied: list[str] = []
    monkeypatch.setattr(
        history_module, "open_containing_folder",
        lambda path: (folders.append(path) or (True, "")),
    )
    monkeypatch.setattr(history_module, "copy_to_clipboard", copied.append)

    holder = page._actions_cell(task)
    buttons = {
        button.toolTip(): button
        for button in holder.findChildren(QPushButton)
        if button.toolTip()
    }
    buttons["Open containing folder"].click()
    buttons["Copy source URL"].click()
    assert folders == [task.output_dir]
    assert copied == [task.url]
    page.close()
    page.deleteLater()


# ------------------------------------------------------------- playlist helpers
def _write_file(tmp_path: Path, name: str, size: int) -> str:
    path = tmp_path / name
    path.write_bytes(b"x" * size)
    return str(path)


def _playlist_item(
    index: int,
    title: str,
    paths: tuple[str, ...] = (),
    *,
    status: DownloadStatus = DownloadStatus.COMPLETED,
    downloaded_bytes: int | None = None,
    duration: float | None = None,
    uploader: str = "Teacher",
    thumbnail_url: str = "",
) -> DownloadItem:
    size = downloaded_bytes if downloaded_bytes is not None else 0
    return DownloadItem(
        index=index,
        title=title,
        url=f"https://example.org/watch?v=vid{index}",
        video_id=f"vid{index}",
        thumbnail_url=thumbnail_url,
        uploader=uploader,
        duration=duration if duration is not None else 10.0 * index,
        status=status,
        progress=100.0 if status == DownloadStatus.COMPLETED else 0.0,
        downloaded_bytes=size,
        total_bytes=size or None,
        output_paths=paths,
    )


def _playlist_task(
    tmp_path: Path,
    items: tuple[DownloadItem, ...],
    *,
    task_id: str = "playlist-1",
    title: str = "Python Course",
    output_paths: tuple[str, ...] = (),
    completed_at: datetime | None = None,
    thumbnail_url: str = "",
) -> DownloadTask:
    return DownloadTask(
        task_id,
        "https://example.org/playlist?list=abc",
        title,
        DownloadStatus.COMPLETED,
        DownloadOptions(output_dir=str(tmp_path)),
        output_dir=str(tmp_path),
        extractor="youtube",
        uploader="Course Channel",
        thumbnail_url=thumbnail_url,
        completed_at=completed_at or datetime(2026, 1, 5, tzinfo=UTC),
        output_paths=output_paths,
        total_items=len(items),
        current_item=len(items),
        file_type="mp4",
        media_kind="video",
        items=items,
    )


def _standalone_task(
    tmp_path: Path,
    output: str,
    *,
    task_id: str = "solo-1",
    title: str = "Solo Song",
    completed_at: datetime | None = None,
    media_kind: str = "audio",
    file_type: str = "mp3",
    downloaded_bytes: int = 0,
    duration: float | None = None,
) -> DownloadTask:
    return DownloadTask(
        task_id,
        "https://example.org/solo",
        title,
        DownloadStatus.COMPLETED,
        DownloadOptions(
            output_dir=str(tmp_path),
            audio_only=media_kind == "audio",
            audio_format=file_type if media_kind == "audio" else "mp3",
        ),
        output_dir=str(tmp_path),
        extractor="soundcloud",
        uploader="Singer",
        completed_at=completed_at or datetime(2026, 1, 4, tzinfo=UTC),
        output_paths=(output,),
        downloaded_bytes=downloaded_bytes,
        duration=duration,
        file_type=file_type,
        media_kind=media_kind,
    )


def _playlist_fixture(tmp_path: Path) -> tuple[DownloadTask, DownloadTask, dict[str, str]]:
    subtitle = _write_file(tmp_path, "ep1.en.srt", 5)
    ep1 = _write_file(tmp_path, "ep1.mp4", 100)
    ep2 = _write_file(tmp_path, "ep2.mp4", 200)
    ep3 = _write_file(tmp_path, "ep3.mp4", 300)
    failed = _write_file(tmp_path, "ep4.mp4", 50)
    song = _write_file(tmp_path, "solo.mp3", 150)
    playlist = _playlist_task(
        tmp_path,
        (
            _playlist_item(1, "Intro to Python", (subtitle, ep1), downloaded_bytes=100, duration=30),
            _playlist_item(2, "Variables Deep Dive", (ep2,), downloaded_bytes=200, duration=20),
            _playlist_item(3, "Functions Workshop", (ep3,), downloaded_bytes=300, duration=10),
            _playlist_item(
                4, "Broken Lesson", (failed,), status=DownloadStatus.FAILED, downloaded_bytes=50
            ),
        ),
        output_paths=(ep1, ep2, ep3, subtitle, failed),
    )
    standalone = _standalone_task(tmp_path, song)
    return playlist, standalone, {
        "subtitle": subtitle,
        "ep1": ep1,
        "ep2": ep2,
        "ep3": ep3,
        "failed": failed,
        "song": song,
    }


def _grid_widgets(page: LibraryPage) -> list:
    widgets = []
    for index in range(page.grid.count()):
        widget = page.grid.itemAt(index).widget()
        if widget is not None:
            widgets.append(widget)
    return widgets


def _label_texts(widget) -> list[str]:
    return [label.text() for label in widget.findChildren(QLabel)]


# ------------------------------------------------------------ expansion + model
def test_expand_library_tasks_returns_each_completed_playlist_item(tmp_path: Path):
    subtitle = _write_file(tmp_path, "ep1.en.srt", 5)
    ep1 = _write_file(tmp_path, "ep1.mp4", 16)
    ep2 = _write_file(tmp_path, "ep2.webm", 24)
    failed = _write_file(tmp_path, "failed.mp4", 8)
    missing = str(tmp_path / "missing.mp4")
    task = _playlist_task(
        tmp_path,
        (
            _playlist_item(
                1, "Episode One", (subtitle, ep1), downloaded_bytes=20, duration=61,
                thumbnail_url="https://example.org/ep1.jpg",
            ),
            _playlist_item(2, "Episode Two", (ep2,), downloaded_bytes=24, duration=62),
            _playlist_item(3, "Episode Three Missing", (missing,), downloaded_bytes=30),
            _playlist_item(
                4, "Episode Four Failed", (failed,), status=DownloadStatus.FAILED,
                downloaded_bytes=8,
            ),
        ),
        output_paths=(ep1, subtitle, ep2, failed, missing),
        thumbnail_url="https://example.org/task.jpg",
    )

    entries = expand_library_tasks([task])

    assert [entry.playlist_index for entry in entries] == [1, 2]
    assert [entry.title for entry in entries] == ["Episode One", "Episode Two"]
    first, second = entries
    assert first.primary_output == ep1
    assert first.file_type == "mp4"
    assert first.size_bytes == 20
    assert first.duration == 61
    assert first.uploader == "Teacher"
    assert first.thumbnail_url == "https://example.org/ep1.jpg"
    assert first.playlist_title == "Python Course"
    assert first.url == "https://example.org/watch?v=vid1"
    assert second.primary_output == ep2
    assert second.file_type == "webm"
    assert second.thumbnail_url == "https://example.org/task.jpg"

    export_task = first.as_export_task()
    assert export_task.id == "playlist-1:1"
    assert export_task.title == "Episode One"
    assert export_task.url == "https://example.org/watch?v=vid1"
    assert export_task.output_paths == (ep1,)
    assert export_task.items == ()


def test_expand_library_tasks_keeps_legacy_playlist_fallback(tmp_path: Path):
    legacy = _write_file(tmp_path, "legacy.mp4", 12)
    legacy_task = _playlist_task(
        tmp_path,
        (
            _playlist_item(1, "Old One", ()),
            _playlist_item(2, "Old Two", ()),
        ),
        task_id="legacy-playlist",
        title="Legacy Playlist",
        output_paths=(legacy,),
    )
    missing_task = _playlist_task(
        tmp_path,
        (_playlist_item(1, "Gone", (str(tmp_path / "gone.mp4"),)),),
        task_id="missing-playlist",
        title="Missing Playlist",
        output_paths=(str(tmp_path / "gone.mp4"),),
    )

    entries = expand_library_tasks([legacy_task, missing_task])

    assert len(entries) == 1
    entry = entries[0]
    assert entry.task is legacy_task
    assert entry.item is None
    assert entry.title == "Legacy Playlist"
    assert entry.primary_output == legacy
    assert entry.as_export_task() is legacy_task
    assert entry.playlist_index is None
    assert entry.playlist_title == ""


def test_library_manager_includes_playlist_when_only_item_files_exist(
    context: ApplicationContext, tmp_path: Path
):
    ep = _write_file(tmp_path, "item.mp4", 10)
    playlist_with_item_file = _playlist_task(
        tmp_path,
        (
            _playlist_item(1, "Available", (ep,)),
            _playlist_item(2, "Missing", (str(tmp_path / "missing.mp4"),)),
        ),
        task_id="pl-existing",
        output_paths=(),
    )
    playlist_without_files = _playlist_task(
        tmp_path,
        (_playlist_item(1, "Missing", (str(tmp_path / "missing.mp4"),)),),
        task_id="pl-missing",
        output_paths=(),
    )
    single_file = _write_file(tmp_path, "single.mp4", 5)
    single = _standalone_task(
        tmp_path, single_file, task_id="single-existing", title="Single", media_kind="video",
        file_type="mp4", completed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    for task in (playlist_with_item_file, playlist_without_files, single):
        context.downloads._repo.add(task)

    library_ids = {task.id for task in context.downloads.library()}

    assert "pl-existing" in library_ids
    assert "pl-missing" not in library_ids
    assert "single-existing" in library_ids


# --------------------------------------------------------------------- UI tests
def test_library_page_shows_playlist_group_with_individual_video_cards(
    context: ApplicationContext, theme: ThemeManager, tmp_path: Path, monkeypatch
):
    playlist, standalone, paths = _playlist_fixture(tmp_path)
    tasks = [playlist, standalone]
    monkeypatch.setattr(context.downloads, "library", lambda: list(tasks))
    page = LibraryPage(context, theme)

    widgets = _grid_widgets(page)
    assert len(widgets) == 2
    group, single_card = widgets
    assert isinstance(group, PlaylistGroupWidget)
    assert isinstance(single_card, MediaCard)
    assert group.task.id == "playlist-1"
    assert len(group.cards) == 3
    assert [card._entry.title for card in group.cards] == [
        "Intro to Python", "Variables Deep Dive", "Functions Workshop",
    ]
    assert [card._entry.playlist_index for card in group.cards] == [1, 2, 3]
    assert all(card._entry.primary_output for card in group.cards)
    assert group.cards[0]._entry.primary_output == paths["ep1"]

    labels = _label_texts(group)
    assert any("Showing 3 of 4 items" in text for text in labels)
    assert "Playlist #1" in labels
    assert "Playlist #2" in labels
    assert "Playlist #3" in labels
    assert not any("Broken Lesson" in text for text in labels)
    assert page.count_label.text().startswith("4 items")
    assert "1 playlist" in page.count_label.text()
    assert "on disk" in page.count_label.text()
    assert page.export_button.isEnabled()

    opened: list[str] = []
    folders: list[str] = []
    details: list[str] = []
    monkeypatch.setattr(
        library_module, "open_local_path",
        lambda path: (opened.append(path) or (True, "")),
    )
    monkeypatch.setattr(
        library_module, "open_containing_folder",
        lambda path: (folders.append(path) or (True, "")),
    )
    page.details_requested.connect(details.append)

    first_card = group.cards[0]
    buttons = first_card.findChildren(QPushButton)
    next(button for button in buttons if button.text() == "Open").click()
    by_tooltip = {button.toolTip(): button for button in buttons if button.toolTip()}
    by_tooltip["Open containing folder"].click()
    by_tooltip["Details & log"].click()
    assert opened == [paths["ep1"]]
    assert folders == [paths["ep1"]]
    assert details == ["playlist-1"]
    assert all(
        button.toolTip() != "Remove from library (keeps the file)" for button in buttons
    )

    group.details_button.click()
    assert details == ["playlist-1", "playlist-1"]

    group.toggle_button.click()
    assert group.is_collapsed
    assert group.body.isHidden()
    page._apply_filters()
    collapsed = _grid_widgets(page)[0]
    assert isinstance(collapsed, PlaylistGroupWidget)
    assert collapsed.is_collapsed
    assert collapsed.body.isHidden()
    assert collapsed.toggle_button.toolTip() == "Expand playlist"
    collapsed.toggle_button.click()
    assert not collapsed.is_collapsed
    assert "playlist-1" not in page._collapsed_playlists

    page.search_input.setText("Deep Dive")
    page._apply_filters()
    page._search_timer.stop()
    assert [entry.title for entry in page._tasks] == ["Variables Deep Dive"]
    filtered = _grid_widgets(page)[0]
    assert isinstance(filtered, PlaylistGroupWidget)
    assert len(filtered.cards) == 1
    assert any("Showing 1 of 4 items" in text for text in _label_texts(filtered))
    assert "Showing 1 of 4 items" in page.count_label.text()

    page.search_input.setText("Python Course")
    page._apply_filters()
    page._search_timer.stop()
    assert len(page._tasks) == 3
    assert {entry.title for entry in page._tasks} == {
        "Intro to Python", "Variables Deep Dive", "Functions Workshop",
    }

    page.search_input.setText("")
    page._apply_filters()
    page._search_timer.stop()
    audio_index = page.kind_combo.findData("audio")
    page.kind_combo.setCurrentIndex(audio_index)
    assert [entry.title for entry in page._tasks] == ["Solo Song"]
    filtered_widgets = _grid_widgets(page)
    assert len(filtered_widgets) == 1
    assert isinstance(filtered_widgets[0], MediaCard)
    assert not isinstance(filtered_widgets[0], PlaylistGroupWidget)

    page.close()
    page.deleteLater()


def test_library_page_sorts_and_searches_playlist_items_and_files(
    context: ApplicationContext, theme: ThemeManager, tmp_path: Path, monkeypatch
):
    files = [
        _write_file(tmp_path, f"clip-{index}.mp4", 10 * index)
        for index in range(1, 4)
    ]
    playlist = _playlist_task(
        tmp_path,
        (
            _playlist_item(1, "Alpha", (files[0],), downloaded_bytes=100, duration=30),
            _playlist_item(2, "Bravo", (files[1],), downloaded_bytes=300, duration=10),
            _playlist_item(3, "Charlie", (files[2],), downloaded_bytes=200, duration=20),
        ),
        task_id="sort-playlist",
        title="Sort Playlist",
    )
    standalone_file = _write_file(tmp_path, "delta.mp3", 25)
    standalone = _standalone_task(
        tmp_path, standalone_file, task_id="delta", title="Delta", downloaded_bytes=250,
        media_kind="audio", file_type="mp3", duration=15,
    )
    monkeypatch.setattr(context.downloads, "library", lambda: [playlist, standalone])
    page = LibraryPage(context, theme)

    def titles() -> list[str]:
        return [entry.title for entry in page._tasks]

    assert titles() == ["Alpha", "Bravo", "Charlie", "Delta"]

    page.sort_combo.setCurrentIndex(page.sort_combo.findData("oldest"))
    assert titles() == ["Delta", "Alpha", "Bravo", "Charlie"]
    page.sort_combo.setCurrentIndex(page.sort_combo.findData("title"))
    assert titles() == ["Alpha", "Bravo", "Charlie", "Delta"]
    page.sort_combo.setCurrentIndex(page.sort_combo.findData("size"))
    assert titles() == ["Bravo", "Delta", "Charlie", "Alpha"]
    page.sort_combo.setCurrentIndex(page.sort_combo.findData("duration"))
    assert titles() == ["Alpha", "Charlie", "Delta", "Bravo"]
    page.sort_combo.setCurrentIndex(page.sort_combo.findData("title"))

    page.search_input.setText("clip-3")
    page._apply_filters()
    page._search_timer.stop()
    assert titles() == ["Charlie"]

    page.search_input.setText("vid2")
    page._apply_filters()
    page._search_timer.stop()
    assert titles() == ["Bravo"]

    page.search_input.setText("Sort Playlist")
    page._apply_filters()
    page._search_timer.stop()
    assert titles() == ["Alpha", "Bravo", "Charlie"]

    page.close()
    page.deleteLater()


def test_library_page_missing_playlist_file_removes_only_that_card(
    context: ApplicationContext, theme: ThemeManager, tmp_path: Path, monkeypatch
):
    ep1 = _write_file(tmp_path, "one.mp4", 10)
    ep2 = _write_file(tmp_path, "two.mp4", 20)
    playlist = _playlist_task(
        tmp_path,
        (
            _playlist_item(1, "One", (ep1,)),
            _playlist_item(2, "Two", (ep2,)),
        ),
        task_id="partial-playlist",
        title="Partial Playlist",
        output_paths=(ep1, ep2),
    )
    monkeypatch.setattr(context.downloads, "library", lambda: [playlist])
    page = LibraryPage(context, theme)
    group = _grid_widgets(page)[0]
    assert isinstance(group, PlaylistGroupWidget)
    assert len(group.cards) == 2

    notifications: list[tuple[str, str, str]] = []
    context.events.notification.connect(
        lambda level, title, message: notifications.append((level, title, message))
    )
    Path(ep2).unlink()
    page._open_file(group.cards[1]._entry)

    assert notifications and notifications[0][0] == "warning"
    assert notifications[0][1] == "File not found"
    refreshed = _grid_widgets(page)[0]
    assert isinstance(refreshed, PlaylistGroupWidget)
    assert [card._entry.title for card in refreshed.cards] == ["One"]
    assert any("Showing 1 of 2 items" in text for text in _label_texts(refreshed))
    assert page.count_label.text().startswith("1 item")
    assert "1 playlist" in page.count_label.text()

    page.close()
    page.deleteLater()


def test_library_page_removes_whole_playlist_record_and_keeps_files(
    context: ApplicationContext, theme: ThemeManager, tmp_path: Path, monkeypatch
):
    playlist, _standalone, paths = _playlist_fixture(tmp_path)
    tasks = [playlist]
    monkeypatch.setattr(context.downloads, "library", lambda: list(tasks))
    page = LibraryPage(context, theme)
    group = _grid_widgets(page)[0]
    assert isinstance(group, PlaylistGroupWidget)

    confirmations: list[dict] = []
    monkeypatch.setattr(
        dialogs_module,
        "confirm",
        lambda parent, title, text, **kwargs: confirmations.append(
            {"title": title, "text": text, **kwargs}
        ) or True,
    )
    deleted: list[tuple[str, bool]] = []

    def fake_delete(task_id: str, *, delete_file: bool = False):
        deleted.append((task_id, delete_file))
        tasks.clear()
        return True, "Removed playlist from history"

    monkeypatch.setattr(context.downloads, "delete_history", fake_delete)
    notifications: list[tuple[str, str, str]] = []
    context.events.notification.connect(
        lambda level, title, message: notifications.append((level, title, message))
    )

    group.remove_button.click()

    assert deleted == [("playlist-1", False)]
    assert confirmations and confirmations[0]["confirm_text"] == "Remove playlist"
    assert "4 items" in confirmations[0]["text"]
    assert "All downloaded files stay on disk." in confirmations[0]["text"]
    assert any(level == "success" for level, _title, _message in notifications)
    assert page._tasks == []
    assert Path(paths["ep1"]).is_file()

    page.close()
    page.deleteLater()


def test_library_page_export_writes_every_visible_playlist_video(
    context: ApplicationContext, theme: ThemeManager, tmp_path: Path, monkeypatch
):
    playlist, standalone, paths = _playlist_fixture(tmp_path)
    monkeypatch.setattr(context.downloads, "library", lambda: [playlist, standalone])
    page = LibraryPage(context, theme)
    output = tmp_path / "library-export"
    monkeypatch.setattr(
        library_module.QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (str(output), "M3U playlists (*.m3u)"),
    )

    page.export_button.click()

    exported = output.with_suffix(".m3u")
    assert exported.is_file()
    lines = exported.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "#EXTM3U"
    for key in ("ep1", "ep2", "ep3", "song"):
        assert paths[key] in lines
    assert paths["failed"] not in lines
    assert paths["subtitle"] not in lines
    assert "#EXTINF:-1,Teacher - Intro to Python" in lines
    assert "#EXTINF:-1,Teacher - Variables Deep Dive" in lines
    assert "#EXTINF:-1,Teacher - Functions Workshop" in lines
    assert "#EXTINF:-1,Singer - Solo Song" in lines
    assert len([line for line in lines if line.startswith("#EXTINF")]) == 4

    page.close()
    page.deleteLater()


# ------------------------------------------------------------------ channel tests
@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.youtube.com/@PyAcademy", "channel"),
        ("https://www.youtube.com/@PyAcademy/videos", "channel"),
        ("https://m.youtube.com/channel/UC123/videos", "channel"),
        ("https://www.youtube.com/c/PyAcademy", "channel"),
        ("https://www.youtube.com/user/LegacyName", "channel"),
        ("https://www.youtube.com/playlist?list=PL123", "playlist"),
        ("https://vimeo.com/channels/staffpicks", "channel"),
        ("https://www.twitch.tv/somechannel/videos", "channel"),
        ("https://soundcloud.com/artist/tracks", "channel"),
        ("https://example.org/playlist?list=abc", "playlist"),
    ],
)
def test_collection_kind_detects_channels_and_playlists(
    tmp_path: Path, url: str, expected: str
):
    task = _playlist_task(
        tmp_path, (_playlist_item(1, "Video"),), task_id="collection"
    ).with_changes(url=url)
    assert collection_kind_for_task(task) == expected


def test_plain_download_has_no_collection_kind(tmp_path: Path):
    output = _write_file(tmp_path, "solo.mp4", 10)
    task = _standalone_task(tmp_path, output, media_kind="video", file_type="mp4")
    assert collection_kind_for_task(task) == ""


def test_channel_metadata_plans_per_video_items(
    context: ApplicationContext, tmp_path: Path
):
    url = "https://www.youtube.com/@PyAcademy/videos"
    meta = MediaMetadata.from_ytdlp(
        {
            "_type": "playlist",
            "id": "UC123",
            "title": "PyAcademy - Videos",
            "uploader": "PyAcademy",
            "channel": "PyAcademy",
            "channel_id": "UC123",
            "extractor": "youtube:tab",
            "extractor_key": "YoutubeTab",
            "webpage_url": url,
            "playlist_count": 2,
            "entries": [
                {
                    "id": "video-a",
                    "title": "Lesson One",
                    "url": "https://www.youtube.com/watch?v=video-a",
                    "duration": 120,
                    "uploader": "PyAcademy",
                    "thumbnail": "https://i.ytimg.com/vi/video-a/hq.jpg",
                },
                {
                    "id": "video-b",
                    "title": "Lesson Two",
                    "url": "https://www.youtube.com/watch?v=video-b",
                    "duration": 180,
                    "uploader": "PyAcademy",
                    "thumbnail": "https://i.ytimg.com/vi/video-b/hq.jpg",
                },
            ],
        },
        url,
    )

    assert meta.is_playlist
    assert meta.playlist_count == 2
    items = context.downloads._plan_items_for_metadata(
        meta, DownloadOptions(output_dir=str(tmp_path))
    )
    assert [item.index for item in items] == [1, 2]
    assert [item.title for item in items] == ["Lesson One", "Lesson Two"]
    assert [item.url for item in items] == [
        "https://www.youtube.com/watch?v=video-a",
        "https://www.youtube.com/watch?v=video-b",
    ]
    assert [item.thumbnail_url for item in items] == [
        "https://i.ytimg.com/vi/video-a/hq.jpg",
        "https://i.ytimg.com/vi/video-b/hq.jpg",
    ]
    assert all(item.status == DownloadStatus.PENDING for item in items)


def test_library_page_labels_and_removes_channel_collections(
    context: ApplicationContext, theme: ThemeManager, tmp_path: Path, monkeypatch
):
    channel_url = "https://www.youtube.com/@PyAcademy/videos"
    ep1 = _write_file(tmp_path, "channel-1.mp4", 10)
    ep2 = _write_file(tmp_path, "channel-2.mp4", 20)
    channel = _playlist_task(
        tmp_path,
        (
            _playlist_item(1, "Lesson One", (ep1,), uploader="PyAcademy"),
            _playlist_item(2, "Lesson Two", (ep2,), uploader="PyAcademy"),
        ),
        task_id="channel-1",
        title="PyAcademy - Videos",
        output_paths=(ep1, ep2),
    ).with_changes(
        url=channel_url,
        extractor="YoutubeTab",
        uploader="PyAcademy",
    )
    tasks = [channel]
    monkeypatch.setattr(context.downloads, "library", lambda: list(tasks))
    page = LibraryPage(context, theme)

    group = _grid_widgets(page)[0]
    assert isinstance(group, PlaylistGroupWidget)
    assert group.collection_kind == "channel"
    assert group.collection_label == "Channel"
    labels = _label_texts(group)
    assert "Channel" in labels
    assert "Channel #1" in labels
    assert "Channel #2" in labels
    assert not any("Playlist" in text for text in labels)
    assert group.details_button.toolTip() == "Channel details & log"
    assert group.remove_button.toolTip() == "Remove channel from library (keeps files)"
    assert group.toggle_button.toolTip() == "Collapse channel"
    summary = page.count_label.text()
    assert summary.startswith("2 items")
    assert "1 channel" in summary
    assert "playlist" not in summary

    page.search_input.setText("PyAcademy")
    page._apply_filters()
    page._search_timer.stop()
    assert [entry.title for entry in page._tasks] == ["Lesson One", "Lesson Two"]

    group = _grid_widgets(page)[0]
    confirmations: list[dict] = []
    monkeypatch.setattr(
        dialogs_module,
        "confirm",
        lambda parent, title, text, **kwargs: confirmations.append(
            {"title": title, "text": text, **kwargs}
        ) or True,
    )
    deleted: list[tuple[str, bool]] = []

    def fake_delete(task_id: str, *, delete_file: bool = False):
        deleted.append((task_id, delete_file))
        tasks.clear()
        return True, "Removed channel from history"

    monkeypatch.setattr(context.downloads, "delete_history", fake_delete)
    group.remove_button.click()

    assert deleted == [("channel-1", False)]
    assert confirmations and confirmations[0]["confirm_text"] == "Remove channel"
    assert "Remove the channel" in confirmations[0]["text"]
    assert "2 items" in confirmations[0]["text"]
    assert "All downloaded files stay on disk." in confirmations[0]["text"]
    assert page._tasks == []

    page.close()
    page.deleteLater()


def test_library_page_merges_repeat_channel_runs_and_dedupes_videos(
    context: ApplicationContext, theme: ThemeManager, tmp_path: Path, monkeypatch
):
    ep1 = _write_file(tmp_path, "short-1.mp4", 10)
    ep2 = _write_file(tmp_path, "short-2.mp4", 20)
    ep3 = _write_file(tmp_path, "short-3.mp4", 30)
    first = _playlist_task(
        tmp_path,
        (
            _playlist_item(1, "Short One", (ep1,), uploader="PyAcademy").with_changes(
                video_id="short1", url="https://www.youtube.com/shorts/short1",
            ),
            _playlist_item(2, "Short Two", (ep2,), uploader="PyAcademy").with_changes(
                video_id="short2", url="https://www.youtube.com/shorts/short2",
            ),
        ),
        task_id="channel-run-1",
        title="PyAcademy - Shorts",
        output_paths=(ep1, ep2),
        completed_at=datetime(2026, 1, 6, tzinfo=UTC),
    ).with_changes(
        url="https://www.youtube.com/@PyAcademy/shorts",
        extractor="YoutubeTab",
        uploader="PyAcademy",
    )
    second = _playlist_task(
        tmp_path,
        (
            _playlist_item(1, "Short Two", (ep2,), uploader="PyAcademy").with_changes(
                video_id="short2", url="https://www.youtube.com/shorts/short2",
            ),
            _playlist_item(2, "Short Three", (ep3,), uploader="PyAcademy").with_changes(
                video_id="short3", url="https://www.youtube.com/shorts/short3",
            ),
        ),
        task_id="channel-run-2",
        title="PyAcademy - Shorts",
        output_paths=(ep2, ep3),
        completed_at=datetime(2026, 1, 5, tzinfo=UTC),
    ).with_changes(
        url="https://www.youtube.com/@pyacademy/shorts/",
        extractor="YoutubeTab",
        uploader="PyAcademy",
    )
    tasks = [first, second]
    monkeypatch.setattr(context.downloads, "library", lambda: list(tasks))
    page = LibraryPage(context, theme)

    widgets = _grid_widgets(page)
    assert len(widgets) == 1
    group = widgets[0]
    assert isinstance(group, PlaylistGroupWidget)
    assert group.collection_kind == "channel"
    assert group.collection_title == "PyAcademy"
    assert len(group.tasks) == 2
    assert [card._entry.title for card in group.cards] == [
        "Short One", "Short Two", "Short Three",
    ]
    assert [card._entry.collection_index for card in group.cards] == [1, 2, 3]
    assert [entry.title for entry in page._tasks] == [
        "Short One", "Short Two", "Short Three",
    ]
    labels = _label_texts(group)
    assert any("3 items" in text for text in labels)
    assert page.count_label.text().startswith("3 items")
    assert "1 channel" in page.count_label.text()
    assert "2 channels" not in page.count_label.text()

    confirmations: list[dict] = []
    monkeypatch.setattr(
        dialogs_module,
        "confirm",
        lambda parent, title, text, **kwargs: confirmations.append(
            {"title": title, "text": text, **kwargs}
        ) or True,
    )
    deleted: list[tuple[str, bool]] = []

    def fake_delete(task_id: str, *, delete_file: bool = False):
        deleted.append((task_id, delete_file))
        return True, "Removed from history"

    monkeypatch.setattr(context.downloads, "delete_history", fake_delete)
    group.remove_button.click()

    assert deleted == [("channel-run-1", False), ("channel-run-2", False)]
    assert confirmations and confirmations[0]["confirm_text"] == "Remove channel"
    assert "3 items" in confirmations[0]["text"]

    page.close()
    page.deleteLater()


# ----------------------------------------------------------------- export tests
def test_export_library_m3u_expands_playlist_and_picks_media_over_sidecars(tmp_path: Path):
    subtitle = _write_file(tmp_path, "lesson.en.srt", 3)
    ep1 = _write_file(tmp_path, "lesson.mp4", 10)
    ep2 = _write_file(tmp_path, "second.mp3", 10)
    failed = _write_file(tmp_path, "failed.mp4", 10)
    playlist = _playlist_task(
        tmp_path,
        (
            _playlist_item(1, "Lesson One", (subtitle, ep1), uploader="Teacher"),
            _playlist_item(2, "Lesson Two", (ep2,), uploader=""),
            _playlist_item(
                3, "Lesson Failed", (failed,), status=DownloadStatus.FAILED,
            ),
        ),
        task_id="export-playlist",
        title="Export Course",
        output_paths=(ep1, ep2, failed, subtitle),
    )
    single_sub = _write_file(tmp_path, "single.en.srt", 3)
    single_media = _write_file(tmp_path, "single.mkv", 12)
    single = _standalone_task(
        tmp_path, single_media, task_id="single-export", title="Single Clip",
        media_kind="video", file_type="mkv",
    ).with_changes(output_paths=(single_sub, single_media))
    legacy = _write_file(tmp_path, "legacy-playlist.mp4", 4)
    legacy_task = _playlist_task(
        tmp_path,
        (_playlist_item(1, "Legacy item with no path", ()),),
        task_id="legacy-export",
        title="Legacy Export",
        output_paths=(legacy,),
    )

    output = ExportService().export_library_m3u(
        [playlist, single, legacy_task], tmp_path / "library.m3u"
    )

    lines = output.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "#EXTM3U"
    assert ep1 in lines and ep2 in lines and single_media in lines and legacy in lines
    assert failed not in lines
    assert subtitle not in lines and single_sub not in lines
    assert "#EXTINF:-1,Teacher - Lesson One" in lines
    assert "#EXTINF:-1,Course Channel - Lesson Two" in lines
    assert "#EXTINF:-1,Singer - Single Clip" in lines
    assert "#EXTINF:-1,Course Channel - Legacy Export" in lines
    assert len([line for line in lines if line.startswith("#EXTINF")]) == 4
