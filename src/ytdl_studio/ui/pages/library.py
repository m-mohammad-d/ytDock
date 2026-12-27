"""Media Library page: completed downloads that still exist on disk, shown as cards."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.downloads.models import DownloadTask
from ytdl_studio.ui.components.common import (
    Badge,
    EmptyState,
    IconButton,
    PageHeader,
    SearchInput,
    ThumbnailWidget,
    label,
)
from ytdl_studio.ui.desktop import open_containing_folder, open_local_path
from ytdl_studio.ui.theme import ThemeManager
from ytdl_studio.utils.formatting import format_bytes, format_duration, truncate

_SORT_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Newest first", "newest"),
    ("Oldest first", "oldest"),
    ("Title A–Z", "title"),
    ("Largest first", "size"),
    ("Longest duration", "duration"),
)


class MediaCard(QFrame):
    """One completed media item with thumbnail and quick actions."""

    def __init__(
        self,
        app: ApplicationContext,
        theme: ThemeManager,
        task: DownloadTask,
        *,
        on_open,
        on_folder,
        on_details,
        on_remove,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._task = task
        self._on_open = on_open
        self._on_folder = on_folder
        self.setProperty("role", "card_hover")
        self.setMinimumWidth(264)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(9)

        thumb_holder = QHBoxLayout()
        thumb_holder.setContentsMargins(0, 0, 0, 0)
        self.thumb = ThumbnailWidget(app.thumbnails, theme, 264, 148, radius=10)
        thumb_holder.addWidget(self.thumb, 0, Qt.AlignmentFlag.AlignHCenter)
        thumb_holder.addStretch(0)
        layout.addLayout(thumb_holder)
        self.thumb.set_media(task.thumbnail_url, task.media_kind)

        title = label(truncate(task.display_title, 58), "h3")
        title.setToolTip(task.title or task.url)
        layout.addWidget(title)

        meta_parts = [part for part in (
            task.uploader or task.extractor,
            format_duration(task.duration) if task.duration else "",
            format_bytes(task.downloaded_bytes) if task.downloaded_bytes else "",
        ) if part]
        meta = label("  ·  ".join(meta_parts) or task.url, "faint")
        meta.setToolTip(task.url)
        layout.addWidget(meta)

        badges = QHBoxLayout()
        badges.setSpacing(6)
        badges.addWidget(Badge(task.effective_file_type.upper(), "accent"))
        badges.addWidget(Badge("Audio" if task.media_kind == "audio" else "Video", "purple" if task.media_kind == "audio" else "cyan"))
        primary = Path(task.primary_output)
        if primary and not primary.is_file():
            badges.addWidget(Badge("File missing", "warning"))
        badges.addStretch(1)
        layout.addLayout(badges)
        layout.addStretch(1)

        actions = QHBoxLayout()
        actions.setSpacing(4)
        open_button = QPushButton("Open")
        open_button.setProperty("variant", "secondary")
        open_button.clicked.connect(on_open)
        actions.addWidget(open_button)
        folder_button = IconButton("", "folder", theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Open containing folder")
        folder_button.clicked.connect(on_folder)
        actions.addWidget(folder_button)
        details_button = IconButton("", "file_text", theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Details & log")
        details_button.clicked.connect(on_details)
        actions.addWidget(details_button)
        actions.addStretch(1)
        remove_button = IconButton("", "trash", theme, color_key="danger", variant="icon_danger", icon_only=True, tooltip="Remove from library (keeps the file)")
        remove_button.clicked.connect(on_remove)
        actions.addWidget(remove_button)
        layout.addLayout(actions)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        self._on_open()
        super().mouseDoubleClickEvent(event)


class LibraryPage(QWidget):
    navigate_requested = Signal(str)
    details_requested = Signal(str)

    def __init__(self, app: ApplicationContext, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._app = app
        self._theme = theme
        self._all_tasks: list[DownloadTask] = []
        self._tasks: list[DownloadTask] = []
        self._columns = 0
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(180)
        self._refresh_timer.timeout.connect(self.refresh)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)
        self._search_timer.timeout.connect(self._apply_filters)
        self._build()
        self._connect()
        self.refresh()

    # ===================================================================== build
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header_wrap = QWidget()
        head = QVBoxLayout(header_wrap)
        head.setContentsMargins(28, 24, 28, 14)
        head.setSpacing(14)
        self.refresh_button = IconButton("", "refresh", self._theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Re-scan completed files on disk")
        self.refresh_button.clicked.connect(self.refresh)
        self.export_button = IconButton("Export playlist (.m3u)", "list", self._theme, color_key="text", variant="secondary", size=14)
        self.export_button.clicked.connect(self._export_m3u)
        head.addWidget(PageHeader(
            "Media Library",
            "Completed downloads that are still on disk. Files removed outside the app disappear from here on refresh.",
            self._theme,
            actions=[self.refresh_button, self.export_button],
        ))

        filter_card = QFrame()
        filter_card.setProperty("role", "card")
        fl = QHBoxLayout(filter_card)
        fl.setContentsMargins(12, 10, 12, 10)
        fl.setSpacing(8)
        self.search_input = SearchInput(self._theme, "Search library by title, uploader, or file name…")
        self.search_input.textChanged.connect(lambda _t: self._search_timer.start())
        fl.addWidget(self.search_input, 1)
        self.kind_combo = QComboBox()
        for text, value in (("All media", ""), ("Video", "video"), ("Audio", "audio")):
            self.kind_combo.addItem(text, value)
        self.kind_combo.currentIndexChanged.connect(self._apply_filters)
        fl.addWidget(self.kind_combo)
        self.sort_combo = QComboBox()
        for text, value in _SORT_OPTIONS:
            self.sort_combo.addItem(text, value)
        self.sort_combo.currentIndexChanged.connect(self._apply_filters)
        fl.addWidget(self.sort_combo)
        head.addWidget(filter_card)
        self.count_label = label("", "muted")
        head.addWidget(self.count_label)
        outer.addWidget(header_wrap)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_content = QWidget()
        self.scroll_content.setObjectName("PageScrollContent")
        scroll_root = QVBoxLayout(self.scroll_content)
        scroll_root.setContentsMargins(28, 4, 28, 28)
        scroll_root.setSpacing(14)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(14)
        scroll_root.addLayout(self.grid)
        self.empty_state = EmptyState(
            self._theme, "library", "Your library is empty",
            "Completed downloads appear here with thumbnails, duration, and quick access to the file and its folder.",
            "New Download", lambda: self.navigate_requested.emit("new_download"),
        )
        scroll_root.addWidget(self.empty_state)
        scroll_root.addStretch(1)
        self.scroll.setWidget(self.scroll_content)
        outer.addWidget(self.scroll, 1)

    # =================================================================== signals
    def _connect(self) -> None:
        bus = self._app.events
        bus.download_updated.connect(self._on_task_event)
        bus.download_removed.connect(lambda _id: self._schedule())
        bus.queue_changed.connect(self._schedule)

    def _on_task_event(self, task: DownloadTask) -> None:
        if task.status.is_terminal or task.id in {t.id for t in self._all_tasks}:
            self._schedule()

    def _schedule(self, *_args) -> None:
        if self.isVisible():
            self._refresh_timer.start()

    def on_show(self) -> None:
        self.refresh()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        cols = self._preferred_columns()
        if cols != self._columns and self._tasks:
            self._columns = cols
            self._rebuild_grid()

    def _preferred_columns(self) -> int:
        available = max(300, self.scroll.viewport().width() - 56)
        return max(1, min(5, available // 296))

    # ==================================================================== refresh
    def refresh(self) -> None:
        self._all_tasks = self._app.downloads.library()
        self._apply_filters()

    def _apply_filters(self, *_args) -> None:
        search = self.search_input.text().strip().lower()
        kind = str(self.kind_combo.currentData() or "")
        sort_key = str(self.sort_combo.currentData() or "newest")
        tasks = []
        for task in self._all_tasks:
            if kind == "audio" and task.media_kind != "audio":
                continue
            if kind == "video" and task.media_kind == "audio":
                continue
            if search:
                haystack = " ".join((task.title, task.uploader, task.extractor, task.url, " ".join(Path(p).name for p in task.output_paths))).lower()
                if search not in haystack:
                    continue
            tasks.append(task)
        if sort_key == "oldest":
            tasks.sort(key=lambda t: t.completed_at or t.created_at or 0)  # type: ignore[arg-type, return-value]
        elif sort_key == "title":
            tasks.sort(key=lambda t: t.display_title.lower())
        elif sort_key == "size":
            tasks.sort(key=lambda t: t.downloaded_bytes or 0, reverse=True)
        elif sort_key == "duration":
            tasks.sort(key=lambda t: t.duration or 0, reverse=True)
        else:
            tasks.sort(key=lambda t: t.completed_at or t.created_at, reverse=True)  # type: ignore[arg-type]
        self._tasks = tasks
        self._columns = self._preferred_columns()
        self._rebuild_grid()
        self._update_summary()

    def _rebuild_grid(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for column in range(max(self._columns, 1)):
            self.grid.setColumnStretch(column, 1)
        if not self._tasks:
            self.empty_state.setVisible(True)
            filters_active = bool(self.search_input.text().strip() or self.kind_combo.currentIndex() > 0)
            if self._all_tasks and filters_active:
                self.empty_state.title_label.setText("No library items match")
                self.empty_state.desc_label.setText("Try a different search term or media type filter.")
                if self.empty_state.action_button is not None:
                    self.empty_state.action_button.hide()
            else:
                self.empty_state.title_label.setText("Your library is empty")
                self.empty_state.desc_label.setText(
                    "Completed downloads appear here with thumbnails, duration, and quick access to the file and its folder."
                )
                if self.empty_state.action_button is not None:
                    self.empty_state.action_button.show()
            return
        self.empty_state.setVisible(False)
        cols = max(1, self._columns)
        for index, task in enumerate(self._tasks):
            card = MediaCard(
                self._app, self._theme, task,
                on_open=lambda _checked=False, t=task: self._open_file(t),
                on_folder=lambda _checked=False, t=task: self._open_folder(t),
                on_details=lambda _checked=False, t=task: self.details_requested.emit(t.id),
                on_remove=lambda _checked=False, t=task: self._remove(t),
            )
            self.grid.addWidget(card, index // cols, index % cols, Qt.AlignmentFlag.AlignTop)

    def _update_summary(self) -> None:
        total_all = len(self._all_tasks)
        shown = len(self._tasks)
        size = sum(t.downloaded_bytes or 0 for t in self._tasks)
        if total_all == shown:
            text = f"{shown} item{'s' if shown != 1 else ''}"
        else:
            text = f"Showing {shown} of {total_all} item{'s' if total_all != 1 else ''}"
        if size:
            text += f"  ·  {format_bytes(size)} on disk"
        self.count_label.setText(text)
        self.export_button.setEnabled(bool(self._tasks))

    # ==================================================================== actions
    def _open_file(self, task: DownloadTask) -> None:
        path = next((p for p in task.output_paths if Path(p).is_file()), "")
        if not path:
            self._app.events.notification.emit("warning", "File not found", "The output file no longer exists on disk. Refreshing the library.")
            self.refresh()
            return
        ok, message = open_local_path(path)
        if not ok:
            self._app.events.notification.emit("warning", "Could not open file", message)

    def _open_folder(self, task: DownloadTask) -> None:
        target = next((p for p in task.output_paths if Path(p).is_file()), task.output_dir)
        ok, message = open_containing_folder(target)
        if not ok:
            self._app.events.notification.emit("warning", "Could not open folder", message)

    def _remove(self, task: DownloadTask) -> None:
        from ytdl_studio.ui.dialogs import confirm

        if not confirm(
            self, "Remove from library",
            f"Remove “{truncate(task.display_title, 60)}” from the library and history?\n\nThe downloaded file stays on disk.",
            confirm_text="Remove entry",
        ):
            return
        try:
            ok, message = self._app.downloads.delete_history(task.id, delete_file=False)
        except Exception as exc:  # noqa: BLE001
            self._app.events.notification.emit("warning", "Could not remove library item", str(exc))
            return
        if ok:
            self._app.events.notification.emit("success", "Removed from library", message)
        else:
            self._app.events.notification.emit("warning", "Could not remove library item", message)
        self.refresh()

    def _export_m3u(self) -> None:
        if not self._tasks:
            return
        default_dir = Path(self._app.settings.get_str("download.directory")).expanduser()
        path, _filter = QFileDialog.getSaveFileName(
            self, "Export library playlist", str(default_dir / "ytdl-studio-library.m3u"),
            "M3U playlists (*.m3u)",
        )
        if not path:
            return
        chosen = Path(path)
        if not chosen.suffix:
            chosen = chosen.with_suffix(".m3u")
        try:
            written = self._app.export_service.export_library_m3u(self._tasks, chosen)
        except Exception as exc:  # noqa: BLE001
            self._app.events.notification.emit("error", "Export failed", str(exc))
            return
        self._app.events.notification.emit(
            "success", "Playlist exported",
            f"{len(self._tasks)} item(s) written to {written}",
        )
