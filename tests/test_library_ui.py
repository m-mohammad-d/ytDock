"""Regression tests for card action callbacks receiving Qt's checked flag."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QPushButton

import ytdl_studio.ui.pages.history as history_module
import ytdl_studio.ui.pages.library as library_module
from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.downloads.models import DownloadOptions, DownloadStatus, DownloadTask
from ytdl_studio.ui.pages.history import HistoryPage
from ytdl_studio.ui.pages.library import LibraryPage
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
