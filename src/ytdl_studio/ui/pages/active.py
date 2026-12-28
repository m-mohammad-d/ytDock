"""Active Downloads page: live progress cards with pause/resume/cancel controls."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.downloads.models import DownloadStatus, DownloadTask
from ytdl_studio.ui.components.common import (
    Badge,
    EmptyState,
    IconButton,
    IconTile,
    PageHeader,
    ThumbnailWidget,
    card,
    label,
    status_tone,
)
from ytdl_studio.ui.theme import ThemeManager
from ytdl_studio.utils.formatting import (
    format_bytes,
    format_eta,
    format_speed,
    truncate,
)


class ActiveRow(QFrame):
    pause_requested = Signal(str)
    resume_requested = Signal(str)
    cancel_requested = Signal(str)
    details_requested = Signal(str)
    folder_requested = Signal(str)

    def __init__(self, app: ApplicationContext, theme: ThemeManager, task: DownloadTask, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._app = app
        self._theme = theme
        self._task_id = task.id
        self._last_status: DownloadStatus | None = None
        self.setProperty("role", "card")
        self._build()
        self.update_task(task)

    def _build(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 14, 16, 14)
        layout.setSpacing(14)

        self.thumb = ThumbnailWidget(self._app.thumbnails, self._theme, 148, 84, radius=10)
        layout.addWidget(self.thumb, 0, Qt.AlignmentFlag.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title_label = label("", "h3")
        self.title_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        top.addWidget(self.title_label, 1)
        self.status_badge = Badge("", "accent")
        top.addWidget(self.status_badge, 0, Qt.AlignmentFlag.AlignTop)
        col.addLayout(top)

        self.sub_label = label("", "faint")
        col.addWidget(self.sub_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setRange(0, 1000)
        col.addWidget(self.progress_bar)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        self.detail_label = label("", "muted")
        bottom.addWidget(self.detail_label, 1)
        self.percent_label = label("", "h3")
        bottom.addWidget(self.percent_label)
        col.addLayout(bottom)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.pause_button = IconButton("Pause", "pause", self._theme, color_key="warning", variant="secondary", size=14)
        self.pause_button.clicked.connect(self._on_pause_clicked)
        self.cancel_button = IconButton("Cancel", "stop", self._theme, color_key="danger", variant="danger", size=14)
        self.cancel_button.clicked.connect(lambda: self.cancel_requested.emit(self._task_id))
        self.details_button = IconButton("Details & log", "file_text", self._theme, color_key="text", variant="ghost", size=14)
        self.details_button.clicked.connect(lambda: self.details_requested.emit(self._task_id))
        actions.addWidget(self.pause_button)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.details_button)
        actions.addStretch(1)
        col.addLayout(actions)
        layout.addLayout(col, 1)

        if not self._app.process_manager.supports_pause:
            self.pause_button.setToolTip("Pausing a running process is not supported on Windows. Cancel and retry later; partial files resume.")

    def _on_pause_clicked(self) -> None:
        if self._last_status == DownloadStatus.PAUSED:
            self.resume_requested.emit(self._task_id)
        else:
            self.pause_requested.emit(self._task_id)

    def update_task(self, task: DownloadTask) -> None:
        self._last_status = task.status
        self.title_label.setText(truncate(task.display_title, 84))
        self.title_label.setToolTip(task.title or task.url)
        self.sub_label.setText("  ·  ".join(part for part in (task.extractor or "media", task.uploader, truncate(task.url, 72)) if part))
        self.thumb.set_media(task.thumbnail_url, task.media_kind)
        self.status_badge.set_state(task.status.label, status_tone(task.status))

        status = task.status
        indeterminate = status in {DownloadStatus.EXTRACTING, DownloadStatus.PROCESSING}
        if indeterminate:
            self.progress_bar.setRange(0, 0)
            self.percent_label.setText(status.label)
            self.detail_label.setText(
                "Preparing streams…" if status == DownloadStatus.EXTRACTING
                else "Running post-processing with FFmpeg…"
            )
        else:
            percent = max(0.0, min(100.0, float(task.progress or 0.0)))
            self.progress_bar.setRange(0, 1000)
            if self.progress_bar.value() != int(percent * 10):
                self.progress_bar.setValue(int(percent * 10))
            parts: list[str] = []
            if task.total_bytes:
                parts.append(f"{format_bytes(task.downloaded_bytes)} / {format_bytes(task.total_bytes)}")
            elif task.downloaded_bytes:
                parts.append(f"{format_bytes(task.downloaded_bytes)} downloaded")
            if task.retry_count:
                parts.append(f"retry {task.retry_count}")
            if task.total_items and task.total_items > 1:
                parts.append(f"item {task.current_item or 1} of {task.total_items}")
            if status == DownloadStatus.PAUSED:
                parts.append("paused — resume to continue")
                self.percent_label.setText(f"{percent:.1f}%")
            else:
                if task.speed:
                    parts.append(format_speed(task.speed))
                if task.eta is not None:
                    parts.append(f"ETA {format_eta(task.eta)}")
                self.percent_label.setText(f"{percent:.1f}%")
            self.detail_label.setText("  ·  ".join(parts) or "Waiting for progress…")

        variant = "warning" if status == DownloadStatus.PAUSED else "accent"
        if variant != (self.progress_bar.property("variant") or ""):
            self.progress_bar.setProperty("variant", variant)
            self.progress_bar.style().unpolish(self.progress_bar)
            self.progress_bar.style().polish(self.progress_bar)

        if status == DownloadStatus.PAUSED:
            self.pause_button.setText("Resume")
            self.pause_button.set_icon("play", "success")
            self.pause_button.setEnabled(True)
            self.pause_button.setToolTip("Resume the suspended download process")
        else:
            self.pause_button.setText("Pause")
            self.pause_button.set_icon("pause", "warning")
            supported = self._app.process_manager.supports_pause
            self.pause_button.setEnabled(supported)
            if supported:
                self.pause_button.setToolTip("Suspend the yt-dlp process (SIGSTOP). The connection stays open.")
        self.cancel_button.setEnabled(True)


class ActivePage(QWidget):
    navigate_requested = Signal(str)
    details_requested = Signal(str)

    def __init__(self, app: ApplicationContext, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._app = app
        self._theme = theme
        self._rows: dict[str, ActiveRow] = {}
        self._signature: tuple[str, ...] = ()
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(120)
        self._refresh_timer.timeout.connect(self.refresh)
        self._build()
        self._connect()
        self.refresh()

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("PageScrollContent")
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(16)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        root.addWidget(PageHeader(
            "Active Downloads",
            "Live progress for downloads currently running. Pause, resume, or cancel individual tasks.",
            self._theme,
        ))

        summary = card()
        sl = QHBoxLayout(summary)
        sl.setContentsMargins(18, 14, 18, 14)
        sl.setSpacing(24)
        self.summary_values: dict[str, object] = {}
        for key, icon_name, color_key, tile_key, title in (
            ("running", "activity", "accent", "accent_soft", "Running"),
            ("paused", "pause", "warning", "warning_soft", "Paused"),
            ("speed", "download", "success", "success_soft", "Combined speed"),
            ("slots", "sliders", "info", "info_soft", "Slots in use"),
        ):
            holder = QHBoxLayout()
            holder.setSpacing(10)
            holder.addWidget(IconTile(icon_name, self._theme, color_key=color_key, tile_key=tile_key, size=36, icon_size=17))
            col = QVBoxLayout()
            col.setSpacing(0)
            value = label("0", "h2")
            col.addWidget(value)
            col.addWidget(label(title, "faint"))
            holder.addLayout(col)
            sl.addLayout(holder)
            self.summary_values[key] = value
        sl.addStretch(1)
        open_queue = IconButton("Open queue", "queue", self._theme, color_key="accent", variant="link")
        open_queue.clicked.connect(lambda: self.navigate_requested.emit("queue"))
        sl.addWidget(open_queue, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(summary)

        self.rows_container = QVBoxLayout()
        self.rows_container.setSpacing(12)
        root.addLayout(self.rows_container)

        self.empty_state = EmptyState(
            self._theme, "activity", "No active downloads",
            "Downloads appear here as soon as a slot is free. Add a link or check the queue for waiting items.",
            "New Download", lambda: self.navigate_requested.emit("new_download"),
        )
        empty_card = card()
        el = QVBoxLayout(empty_card)
        el.setContentsMargins(0, 0, 0, 0)
        el.addWidget(self.empty_state)
        self.empty_card = empty_card
        root.addWidget(empty_card)
        root.addStretch(1)

    def _connect(self) -> None:
        bus = self._app.events
        bus.download_added.connect(self._schedule)
        bus.download_updated.connect(self._on_updated)
        bus.download_removed.connect(lambda _id: self._schedule())
        bus.queue_changed.connect(self._schedule)
        bus.stats_changed.connect(self._refresh_summary)
        self._app.process_manager.process_finished.connect(lambda *_: self._schedule())

    def _on_updated(self, task: DownloadTask) -> None:
        if task.id in self._rows or task.status.is_running_like:
            self._schedule()

    def _schedule(self, *_args) -> None:
        if self.isVisible():
            self._refresh_timer.start()

    def on_show(self) -> None:
        self.refresh()

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        tasks = self._app.downloads.active_tasks(include_paused=True)
        signature = tuple(task.id for task in tasks)
        if signature != self._signature:
            self._signature = signature
            self._rebuild(tasks)
        for task in tasks:
            row = self._rows.get(task.id)
            if row is not None:
                row.update_task(task)
        self.empty_card.setVisible(not tasks)
        self._refresh_summary()

    def _rebuild(self, tasks: list[DownloadTask]) -> None:
        for row in self._rows.values():
            # Keep Qt as the owner until the deferred delete runs. Calling
            # setParent(None) first hands ownership back to Python, so the
            # wrapper can free the C++ widget immediately and then Qt's
            # deferred-delete event frees it a second time.
            self.rows_container.removeWidget(row)
            row.hide()
            row.deleteLater()
        self._rows.clear()
        for task in tasks:
            row = ActiveRow(self._app, self._theme, task)
            row.pause_requested.connect(self._pause)
            row.resume_requested.connect(self._resume)
            row.cancel_requested.connect(self._cancel)
            row.details_requested.connect(self.details_requested.emit)
            self.rows_container.addWidget(row)
            self._rows[task.id] = row

    def _refresh_summary(self, *_args) -> None:
        summary = self._app.downloads.stats()
        self.summary_values["running"].setText(str(summary.active))
        self.summary_values["paused"].setText(str(summary.paused))
        self.summary_values["speed"].setText(format_speed(self._app.downloads.aggregate_speed()))
        self.summary_values["slots"].setText(f"{summary.active + summary.paused} / {self._app.downloads.max_concurrent()}")

    # ------------------------------------------------------------------ actions
    def _pause(self, task_id: str) -> None:
        ok, message = self._app.downloads.pause_task(task_id)
        if not ok:
            self._app.events.notification.emit("warning", "Could not pause download", message)
        self._schedule()

    def _resume(self, task_id: str) -> None:
        ok, message = self._app.downloads.resume_task(task_id)
        if not ok:
            self._app.events.notification.emit("warning", "Could not resume download", message)
        self._schedule()

    def _cancel(self, task_id: str) -> None:
        if not self._app.downloads.cancel_task(task_id):
            self._app.events.notification.emit("warning", "Could not cancel download", "The task is no longer active.")
        self._schedule()
