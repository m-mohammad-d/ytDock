"""Download Queue page: pending tasks with reordering, prioritisation, and removal."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.downloads.models import DownloadStatus, DownloadTask, QueueSummary
from ytdl_studio.ui.components.common import (
    Badge,
    EmptyState,
    IconButton,
    IconTile,
    PageHeader,
    card,
    label,
)
from ytdl_studio.ui.theme import ThemeManager
from ytdl_studio.utils.formatting import (
    format_bytes,
    format_speed,
    format_timestamp,
    truncate,
)


class QueueRow(QFrame):
    move_up = Signal(str)
    move_down = Signal(str)
    prioritize = Signal(str)
    remove = Signal(str)

    def __init__(self, theme: ThemeManager, task: DownloadTask, index: int, total: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._task_id = task.id
        self.setProperty("role", "panel")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 11, 12, 11)
        layout.setSpacing(12)

        self.position_tile = IconTile("clock", theme, color_key="info", tile_key="info_soft", size=38, icon_size=18)
        layout.addWidget(self.position_tile, 0, Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setSpacing(3)
        self.title_label = label(truncate(task.display_title, 90), "h3")
        self.title_label.setToolTip(task.title or task.url)
        text_col.addWidget(self.title_label)
        sub_parts = [f"#{index + 1} in queue"]
        if task.extractor:
            sub_parts.append(task.extractor)
        if task.uploader:
            sub_parts.append(task.uploader)
        if task.total_items and task.total_items > 1:
            sub_parts.append(f"playlist · {task.total_items} items")
        sub_parts.append(f"added {format_timestamp(task.created_at)}")
        self.sub_label = label("  ·  ".join(sub_parts), "faint")
        text_col.addWidget(self.sub_label)
        layout.addLayout(text_col, 1)

        self.selector_badge = Badge(truncate(task.options.format_selector or "default", 26), "muted")
        self.selector_badge.setToolTip(task.options.format_selector or "")
        layout.addWidget(self.selector_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        if task.options.audio_only:
            layout.addWidget(Badge("Audio", "purple"), 0, Qt.AlignmentFlag.AlignVCenter)
        if task.options.raw_cli:
            layout.addWidget(Badge("Raw CLI", "warning"), 0, Qt.AlignmentFlag.AlignVCenter)

        self.up_button = IconButton("", "chevron_up", theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Move up")
        self.up_button.setEnabled(index > 0)
        self.up_button.clicked.connect(lambda: self.move_up.emit(self._task_id))
        self.down_button = IconButton("", "chevron_down", theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Move down")
        self.down_button.setEnabled(index < total - 1)
        self.down_button.clicked.connect(lambda: self.move_down.emit(self._task_id))
        self.start_button = IconButton("Start next", "zap", theme, color_key="accent", variant="secondary", size=14)
        self.start_button.setToolTip("Move to the front of the queue and start now if a slot is free")
        self.start_button.clicked.connect(lambda: self.prioritize.emit(self._task_id))
        self.remove_button = IconButton("", "trash", theme, color_key="danger", variant="icon_danger", icon_only=True, tooltip="Remove from queue")
        self.remove_button.clicked.connect(lambda: self.remove.emit(self._task_id))
        for button in (self.up_button, self.down_button, self.start_button, self.remove_button):
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)


class QueuePage(QWidget):
    navigate_requested = Signal(str)

    def __init__(self, app: ApplicationContext, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._app = app
        self._theme = theme
        self._rows: dict[str, QueueRow] = {}
        self._signature: tuple[str, ...] = ()
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(80)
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
            "Download Queue",
            "Pending downloads waiting for a free slot. Reorder, prioritise, or remove items before they start.",
            self._theme,
        ))

        # Summary strip
        summary_card = card()
        sl = QHBoxLayout(summary_card)
        sl.setContentsMargins(18, 14, 18, 14)
        sl.setSpacing(22)
        self.stat_widgets: dict[str, object] = {}
        for key, icon_name, color_key, tile_key, title in (
            ("pending", "queue", "info", "info_soft", "Queued"),
            ("active", "activity", "accent", "accent_soft", "Running"),
            ("paused", "pause", "warning", "warning_soft", "Paused"),
            ("speed", "download", "success", "success_soft", "Total speed"),
        ):
            holder = QHBoxLayout()
            holder.setSpacing(10)
            holder.addWidget(IconTile(icon_name, self._theme, color_key=color_key, tile_key=tile_key, size=36, icon_size=17))
            text_col = QVBoxLayout()
            text_col.setSpacing(0)
            value = label("0", "h2")
            caption = label(title, "faint")
            text_col.addWidget(value)
            text_col.addWidget(caption)
            holder.addLayout(text_col)
            sl.addLayout(holder)
            self.stat_widgets[key] = value
        sl.addStretch(1)
        self.concurrency_label = label("", "muted")
        sl.addWidget(self.concurrency_label, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(summary_card)

        # Queue card
        queue_card = card()
        ql = QVBoxLayout(queue_card)
        ql.setContentsMargins(16, 14, 16, 16)
        ql.setSpacing(10)
        head = QHBoxLayout()
        self.list_title = label("Up next", "h3")
        head.addWidget(self.list_title, 1)
        self.open_active_button = IconButton("View active downloads", "activity", self._theme, color_key="accent", variant="link")
        self.open_active_button.clicked.connect(lambda: self.navigate_requested.emit("active"))
        head.addWidget(self.open_active_button)
        ql.addLayout(head)
        self.rows_container = QVBoxLayout()
        self.rows_container.setSpacing(8)
        ql.addLayout(self.rows_container)
        self.empty_state = EmptyState(
            self._theme, "queue", "The queue is empty",
            "New downloads wait here when every slot is busy. Add a link or lower the concurrency limit to keep slots available.",
            "New Download", lambda: self.navigate_requested.emit("new_download"),
        )
        ql.addWidget(self.empty_state)
        root.addWidget(queue_card)
        root.addStretch(1)

    def _connect(self) -> None:
        bus = self._app.events
        bus.download_added.connect(self._on_added)
        bus.download_updated.connect(self._on_updated)
        bus.download_removed.connect(lambda _id: self._schedule())
        bus.queue_changed.connect(self._schedule)
        bus.stats_changed.connect(self._refresh_summary)

    def _on_added(self, _task: object) -> None:
        self._schedule()

    def _on_updated(self, task: DownloadTask) -> None:
        if task.status == DownloadStatus.PENDING or task.id in self._rows:
            self._schedule()

    def _schedule(self, *_args) -> None:
        if self.isVisible():
            self._refresh_timer.start()

    def on_show(self) -> None:
        self.refresh()

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        tasks = self._app.downloads.pending_tasks()
        signature = tuple(task.id for task in tasks)
        if signature != self._signature:
            self._signature = signature
            self._rebuild(tasks)
        self.empty_state.setVisible(not tasks)
        self._refresh_summary()

    def _rebuild(self, tasks: list[DownloadTask]) -> None:
        for row in self._rows.values():
            # Keep the widget parented while deleteLater() is pending so
            # PySide's Python wrapper cannot free the C++ object early.
            self.rows_container.removeWidget(row)
            row.hide()
            row.deleteLater()
        self._rows.clear()
        total = len(tasks)
        for index, task in enumerate(tasks):
            row = QueueRow(self._theme, task, index, total)
            row.move_up.connect(lambda task_id: self._app.downloads.move_in_queue(task_id, -1))
            row.move_down.connect(lambda task_id: self._app.downloads.move_in_queue(task_id, 1))
            row.prioritize.connect(self._prioritize)
            row.remove.connect(self._remove)
            self.rows_container.addWidget(row)
            self._rows[task.id] = row
        self.list_title.setText(f"Up next · {total} queued" if total else "Up next")

    def _refresh_summary(self, *_args) -> None:
        summary: QueueSummary = self._app.downloads.stats()
        self.stat_widgets["pending"].setText(str(summary.pending))
        self.stat_widgets["active"].setText(str(summary.active))
        self.stat_widgets["paused"].setText(str(summary.paused))
        self.stat_widgets["speed"].setText(format_speed(self._app.downloads.aggregate_speed()))
        self.concurrency_label.setText(f"Concurrency limit: {self._app.downloads.max_concurrent()} · {format_bytes(summary.total_bytes)} downloaded overall")
        self.open_active_button.setVisible(bool(summary.active or summary.paused))

    def _prioritize(self, task_id: str) -> None:
        if self._app.downloads.prioritize_task(task_id):
            self.refresh()

    def _remove(self, task_id: str) -> None:
        try:
            self._app.downloads.remove_pending(task_id)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            self._app.events.notification.emit("warning", "Could not remove queued download", str(exc))
