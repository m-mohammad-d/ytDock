"""History page: filterable download archive with export and record actions."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.downloads.models import DownloadStatus, DownloadTask, HistoryFilter
from ytdl_studio.services.export_service import EXPORT_FORMATS
from ytdl_studio.ui.components.common import (
    Badge,
    EmptyState,
    IconButton,
    IconTile,
    PageHeader,
    SearchInput,
    card,
    label,
    status_tone,
)
from ytdl_studio.ui.desktop import (
    copy_to_clipboard,
    open_containing_folder,
    open_local_path,
)
from ytdl_studio.ui.theme import ThemeManager
from ytdl_studio.utils.formatting import format_bytes, format_timestamp, truncate

_TERMINAL = (DownloadStatus.COMPLETED, DownloadStatus.FAILED, DownloadStatus.CANCELLED)
_SORT_OPTIONS: tuple[tuple[str, str, bool], ...] = (
    ("Newest first", "created_at", True),
    ("Oldest first", "created_at", False),
    ("Recently finished", "completed_at", True),
    ("Title A–Z", "title", False),
    ("Title Z–A", "title", True),
    ("Largest first", "downloaded_bytes", True),
    ("Extractor A–Z", "extractor", False),
    ("File type A–Z", "file_type", False),
)


def _start_of_day_utc(value: QDate) -> datetime:
    day = value.toPython()
    return datetime.combine(day, time.min).astimezone().astimezone(UTC)


def _end_of_day_utc(value: QDate) -> datetime:
    day = value.toPython()
    return (datetime.combine(day, time.min) + timedelta(days=1)).astimezone().astimezone(UTC) - timedelta(microseconds=1)


class HistoryPage(QWidget):
    navigate_requested = Signal(str)
    details_requested = Signal(str)

    def __init__(self, app: ApplicationContext, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._app = app
        self._theme = theme
        self._tasks: list[DownloadTask] = []
        self._row_ids: list[str] = []
        self._loading = False
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(160)
        self._refresh_timer.timeout.connect(self.refresh)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(220)
        self._search_timer.timeout.connect(self.refresh)
        self._build()
        self._connect()
        self.refresh()

    # ===================================================================== build
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QVBoxLayout()
        root.setContentsMargins(28, 24, 28, 22)
        root.setSpacing(14)
        outer.addLayout(root)

        self.export_json_button = IconButton("Export JSON", "file_text", self._theme, color_key="text", variant="secondary", size=14)
        self.export_json_button.clicked.connect(lambda: self._export("json"))
        self.export_csv_button = IconButton("Export CSV", "list", self._theme, color_key="text", variant="secondary", size=14)
        self.export_csv_button.clicked.connect(lambda: self._export("csv"))
        self.clear_button = IconButton("Clear history", "trash", self._theme, color_key="danger", variant="ghost", size=14)
        self.clear_button.clicked.connect(self._clear_history)
        root.addWidget(PageHeader(
            "History",
            "Review results and output files. Exports include links and local paths.",
            self._theme,
            actions=[self.export_json_button, self.export_csv_button, self.clear_button],
        ))

        # Filters card
        filters = card()
        fl = QVBoxLayout(filters)
        fl.setContentsMargins(14, 12, 14, 12)
        fl.setSpacing(9)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.search_input = SearchInput(self._theme, "Search title, URL, uploader, or extractor…")
        self.search_input.textChanged.connect(lambda _t: self._search_timer.start())
        row1.addWidget(self.search_input, 1)

        self.status_combo = QComboBox()
        for text, value in (("All outcomes", ""), ("Completed", "completed"), ("Failed", "failed"), ("Cancelled", "cancelled")):
            self.status_combo.addItem(text, value)
        self.status_combo.currentIndexChanged.connect(self._on_filter_changed)
        row1.addWidget(self.status_combo)

        self.kind_combo = QComboBox()
        for text, value in (("All media", ""), ("Video", "video"), ("Audio", "audio")):
            self.kind_combo.addItem(text, value)
        self.kind_combo.currentIndexChanged.connect(self._on_filter_changed)
        row1.addWidget(self.kind_combo)

        self.extractor_combo = QComboBox()
        self.extractor_combo.setMinimumWidth(140)
        self.extractor_combo.addItem("All extractors", "")
        self.extractor_combo.currentIndexChanged.connect(self._on_filter_changed)
        fl.addLayout(row1)
        row1 = QHBoxLayout()
        row1.addWidget(self.extractor_combo, 1)

        self.sort_combo = QComboBox()
        for text, key, descending in _SORT_OPTIONS:
            self.sort_combo.addItem(text, (key, descending))
        self.sort_combo.currentIndexChanged.connect(self._on_filter_changed)
        row1.addWidget(self.sort_combo)
        fl.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.from_check = QCheckBox("From")
        self.from_date = QDateEdit()
        self.from_date.setCalendarPopup(True)
        self.from_date.setDisplayFormat("yyyy-MM-dd")
        self.from_date.setDate(QDate.currentDate().addMonths(-1))
        self.from_date.setEnabled(False)
        self.from_check.toggled.connect(self.from_date.setEnabled)
        self.from_check.toggled.connect(self._on_filter_changed)
        self.from_date.dateChanged.connect(self._on_filter_changed)
        self.to_check = QCheckBox("To")
        self.to_date = QDateEdit()
        self.to_date.setCalendarPopup(True)
        self.to_date.setDisplayFormat("yyyy-MM-dd")
        self.to_date.setDate(QDate.currentDate())
        self.to_date.setEnabled(False)
        self.to_check.toggled.connect(self.to_date.setEnabled)
        self.to_check.toggled.connect(self._on_filter_changed)
        self.to_date.dateChanged.connect(self._on_filter_changed)
        row2.addWidget(self.from_check)
        row2.addWidget(self.from_date)
        row2.addSpacing(6)
        row2.addWidget(self.to_check)
        row2.addWidget(self.to_date)
        row2.addSpacing(6)
        self.result_label = label("", "muted")
        fl.addLayout(row2)
        row2 = QHBoxLayout()
        row2.addWidget(self.result_label, 1)
        self.clear_filters_button = IconButton("Clear filters", "x", self._theme, color_key="accent", variant="link", size=13)
        self.clear_filters_button.clicked.connect(self._clear_filters)
        row2.addWidget(self.clear_filters_button)
        fl.addLayout(row2)
        root.addWidget(filters)

        # Table / empty state
        table_card = card()
        tl = QVBoxLayout(table_card)
        tl.setContentsMargins(10, 8, 10, 10)
        tl.setSpacing(0)
        self.stack = QStackedWidget()
        tl.addWidget(self.stack)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Download", "Outcome", "Type", "Size", "Date", "Actions"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(58)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setMouseTracking(True)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 108), (2, 110), (3, 92), (4, 148), (5, 178)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(column, width)
        self.table.cellDoubleClicked.connect(self._on_double_clicked)
        self.stack.addWidget(self.table)

        self.empty_state = EmptyState(
            self._theme, "history", "No history yet",
            "Finished, failed, and cancelled downloads are recorded here with their outputs.",
            "New Download", lambda: self.navigate_requested.emit("new_download"),
        )
        empty_holder = QWidget()
        eh = QVBoxLayout(empty_holder)
        eh.setContentsMargins(0, 0, 0, 0)
        eh.addWidget(self.empty_state)
        self.stack.addWidget(empty_holder)
        root.addWidget(table_card, 1)

    # =================================================================== signals
    def _connect(self) -> None:
        bus = self._app.events
        bus.download_updated.connect(self._on_task_event)
        bus.download_removed.connect(lambda _id: self._schedule())
        bus.queue_changed.connect(self._schedule)

    def _on_task_event(self, task: DownloadTask) -> None:
        if task.status in _TERMINAL or task.id in self._row_ids:
            self._schedule()

    def _on_filter_changed(self, *_args) -> None:
        if not self._loading:
            self.refresh()

    def _schedule(self, *_args) -> None:
        if self.isVisible():
            self._refresh_timer.start()

    def on_show(self) -> None:
        self.refresh()

    # ==================================================================== filters
    def _current_filters(self) -> HistoryFilter:
        status_value = str(self.status_combo.currentData() or "")
        if status_value:
            statuses: tuple[DownloadStatus, ...] = (DownloadStatus(status_value),)
        else:
            statuses = _TERMINAL
        extractor = str(self.extractor_combo.currentData() or "")
        sort_key, descending = self.sort_combo.currentData() or ("created_at", True)
        date_from = _start_of_day_utc(self.from_date.date()) if self.from_check.isChecked() else None
        date_to = _end_of_day_utc(self.to_date.date()) if self.to_check.isChecked() else None
        search = self.search_input.text().strip()
        # Audio/video is filtered on ``media_kind`` in refresh(); the database
        # only stores file_type (container/extension), not media_kind.
        return HistoryFilter(
            search=search,
            statuses=statuses,
            extractors=(extractor,) if extractor else (),
            sort_by=str(sort_key),
            descending=bool(descending),
            date_from=date_from,
            date_to=date_to,
        )

    def _has_active_filters(self) -> bool:
        return bool(
            self.search_input.text().strip()
            or self.status_combo.currentIndex() > 0
            or self.kind_combo.currentIndex() > 0
            or self.extractor_combo.currentIndex() > 0
            or self.from_check.isChecked()
            or self.to_check.isChecked()
        )

    def _clear_filters(self) -> None:
        self._loading = True
        try:
            self.search_input.clear()
            self.status_combo.setCurrentIndex(0)
            self.kind_combo.setCurrentIndex(0)
            self.extractor_combo.setCurrentIndex(0)
            self.from_check.setChecked(False)
            self.to_check.setChecked(False)
            self.from_date.setEnabled(False)
            self.to_date.setEnabled(False)
        finally:
            self._loading = False
        self.refresh()

    def _refresh_extractors(self) -> None:
        current = self.extractor_combo.currentData() or ""
        values = self._app.download_repo.distinct_extractors()
        existing = [self.extractor_combo.itemData(i) for i in range(1, self.extractor_combo.count())]
        if existing == values:
            return
        self._loading = True
        try:
            self.extractor_combo.clear()
            self.extractor_combo.addItem("All extractors", "")
            for value in values:
                self.extractor_combo.addItem(value, value)
            index = self.extractor_combo.findData(current)
            self.extractor_combo.setCurrentIndex(max(index, 0))
        finally:
            self._loading = False

    # ==================================================================== refresh
    def refresh(self) -> None:
        self._refresh_extractors()
        filters = self._current_filters()
        try:
            tasks = self._app.downloads.history(filters)
        except Exception as exc:  # noqa: BLE001 - surface database issues instead of crashing
            self._app.events.notification.emit("error", "History unavailable", str(exc))
            tasks = []
        # Audio/video filter is applied on media_kind, which the SQL filter
        # does not store directly (file_type is the container, e.g. mp3/mp4).
        kind = str(self.kind_combo.currentData() or "")
        if kind in {"audio", "video"}:
            tasks = [t for t in tasks if self._kind_of(t) == kind]
        self._tasks = tasks
        self._populate(tasks)
        self._update_summary(tasks)
        self._update_actions_state()

    @staticmethod
    def _kind_of(task: DownloadTask) -> str:
        if task.media_kind == "audio" or task.options.audio_only:
            return "audio"
        return "video"

    def _populate(self, tasks: list[DownloadTask]) -> None:
        self._row_ids = [task.id for task in tasks]
        self.table.setRowCount(0)
        if not tasks:
            if self._has_active_filters():
                self.empty_state.title_label.setText("No downloads match these filters")
                self.empty_state.desc_label.setText("Try clearing the search or widening the status, media type, extractor, and date filters.")
                if self.empty_state.action_button is not None:
                    self.empty_state.action_button.setText("Clear filters")
                    try:
                        self.empty_state.action_button.clicked.disconnect()
                    except RuntimeError:
                        pass
                    self.empty_state.action_button.clicked.connect(self._clear_filters)
            else:
                self.empty_state.title_label.setText("No history yet")
                self.empty_state.desc_label.setText("Finished, failed, and cancelled downloads are recorded here with their outputs.")
                if self.empty_state.action_button is not None:
                    self.empty_state.action_button.setText("New Download")
                    try:
                        self.empty_state.action_button.clicked.disconnect()
                    except RuntimeError:
                        pass
                    self.empty_state.action_button.clicked.connect(lambda: self.navigate_requested.emit("new_download"))
            self.stack.setCurrentIndex(1)
            return
        self.stack.setCurrentIndex(0)
        for row, task in enumerate(tasks):
            self.table.insertRow(row)
            self.table.setCellWidget(row, 0, self._title_cell(task))
            self.table.setCellWidget(row, 1, self._status_cell(task))
            self._set_item(row, 2, "Audio" if self._kind_of(task) == "audio" else "Video")
            size = task.downloaded_bytes or (task.total_bytes or 0)
            self._set_item(row, 3, format_bytes(size) if size else "—")
            self._set_item(row, 4, format_timestamp(task.completed_at or task.created_at))
            self.table.setCellWidget(row, 5, self._actions_cell(task))

    def _set_item(self, row: int, column: int, text: str) -> None:
        item = QTableWidgetItem(text)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.table.setItem(row, column, item)

    def _title_cell(self, task: DownloadTask) -> QWidget:
        holder = QWidget()
        holder.setStyleSheet("background: transparent;")
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(10)
        is_audio = self._kind_of(task) == "audio"
        layout.addWidget(IconTile(
            "music" if is_audio else "film", self._theme,
            color_key="purple" if is_audio else "accent",
            tile_key="purple_soft" if is_audio else "accent_soft",
            size=34, icon_size=16,
        ))
        col = QVBoxLayout()
        col.setSpacing(1)
        title = label(truncate(task.display_title, 76), "h3")
        title.setToolTip(task.title or task.url)
        col.addWidget(title)
        host = task.extractor or "media"
        sub = "  ·  ".join(part for part in (host, task.uploader, truncate(task.url, 58)) if part)
        col.addWidget(label(sub, "faint"))
        layout.addLayout(col, 1)
        return holder

    def _status_cell(self, task: DownloadTask) -> QWidget:
        holder = QWidget()
        holder.setStyleSheet("background: transparent;")
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(4, 4, 4, 4)
        text = task.status.label
        if task.status == DownloadStatus.FAILED and task.error:
            badge = Badge(text, status_tone(task.status))
            badge.setToolTip(task.error)
        else:
            badge = Badge(text, status_tone(task.status))
        layout.addWidget(badge)
        layout.addStretch(1)
        return holder

    def _actions_cell(self, task: DownloadTask) -> QWidget:
        holder = QWidget()
        holder.setStyleSheet("background: transparent;")
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(1)

        def add(icon_name: str, color_key: str, tooltip: str, slot, variant: str = "icon") -> None:
            button = IconButton("", icon_name, self._theme, color_key=color_key, variant=variant, icon_only=True, tooltip=tooltip)
            button.setFixedSize(28, 28)
            button.clicked.connect(slot)
            layout.addWidget(button)

        if task.status == DownloadStatus.COMPLETED or any(Path(p).is_file() for p in task.output_paths):
            first = next((p for p in task.output_paths if Path(p).is_file()), "")
            if first:
                add("external", "success", "Open file", lambda: self._open_file(first))
                add("folder", "text_muted", "Open containing folder", lambda: self._open_folder(first))
            else:
                add("folder", "text_muted", "Open containing folder", lambda _checked=False, t=task: self._open_folder(t.output_dir))
        if task.status in {DownloadStatus.FAILED, DownloadStatus.CANCELLED}:
            add("rotate", "accent", "Retry this download", lambda: self._retry(task.id))
        if task.status == DownloadStatus.COMPLETED:
            add("download", "accent", "Download again as a new task", lambda: self._redownload(task.id))
        add("file_text", "text_muted", "Details & log", lambda: self.details_requested.emit(task.id))
        add("copy", "text_muted", "Copy source URL", lambda _checked=False, t=task: self._copy_url(t.url))
        add("trash", "danger", "Remove from history…", lambda: self._delete(task.id), variant="icon_danger")
        layout.addStretch(1)
        return holder

    def _update_summary(self, tasks: list[DownloadTask]) -> None:
        total = sum(1 for _ in tasks)
        bytes_total = sum((t.downloaded_bytes or 0) for t in tasks if t.status == DownloadStatus.COMPLETED)
        completed = sum(1 for t in tasks if t.status == DownloadStatus.COMPLETED)
        failed = sum(1 for t in tasks if t.status == DownloadStatus.FAILED)
        parts = [f"{total} record{'s' if total != 1 else ''}"]
        parts.append(f"{completed} completed")
        if failed:
            parts.append(f"{failed} failed")
        if bytes_total:
            parts.append(f"{format_bytes(bytes_total)} downloaded")
        self.result_label.setText("  ·  ".join(parts))
        self.clear_filters_button.setVisible(self._has_active_filters())

    def _update_actions_state(self) -> None:
        has_tasks = bool(self._tasks)
        self.export_json_button.setEnabled(has_tasks)
        self.export_csv_button.setEnabled(has_tasks)
        self.clear_button.setEnabled(bool(self._app.download_repo.list_history(HistoryFilter(statuses=_TERMINAL))))

    # ==================================================================== actions
    def _on_double_clicked(self, row: int, _column: int) -> None:
        if 0 <= row < len(self._tasks):
            self.details_requested.emit(self._tasks[row].id)

    def _open_file(self, path: str) -> None:
        ok, message = open_local_path(path)
        if not ok:
            self._app.events.notification.emit("warning", "Could not open file", message)

    def _open_folder(self, path: str) -> None:
        ok, message = open_containing_folder(path)
        if not ok:
            self._app.events.notification.emit("warning", "Could not open folder", message)

    def _copy_url(self, url: str) -> None:
        copy_to_clipboard(url)
        self._app.events.notification.emit("info", "URL copied", "The source URL was copied to the clipboard.")

    def _retry(self, task_id: str) -> None:
        try:
            self._app.downloads.retry_task(task_id)
        except Exception as exc:  # noqa: BLE001
            self._app.events.notification.emit("warning", "Could not retry download", str(exc))
            return
        self._app.events.notification.emit("info", "Download re-queued", "The task was returned to the queue with its original options.")
        self.navigate_requested.emit("queue")

    def _redownload(self, task_id: str) -> None:
        try:
            created = self._app.downloads.redownload(task_id)
        except Exception as exc:  # noqa: BLE001
            self._app.events.notification.emit("warning", "Could not start a new download", str(exc))
            return
        if created:
            self._app.events.notification.emit("info", "Download queued again", "A new task was created with the same options and URL.")
            self.navigate_requested.emit("queue")
        else:
            self._app.events.notification.emit("info", "Already in progress", "This URL is already queued or downloading.")

    def _delete(self, task_id: str) -> None:
        task = self._app.downloads.get_task(task_id)
        if task is None:
            self.refresh()
            return
        existing = [p for p in task.output_paths if Path(p).is_file()]
        if existing:
            box = QMessageBox(self)
            box.setWindowTitle("Remove download")
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText("Remove this download from history?")
            box.setInformativeText(
                f"“{truncate(task.display_title, 60)}” has {len(existing)} output file(s) on disk.\n\n"
                "Keep files removes only the history record. Delete files also removes the downloaded media from disk."
            )
            entry_button = box.addButton("Keep files & remove entry", QMessageBox.ButtonRole.AcceptRole)
            files_button = box.addButton("Delete files too", QMessageBox.ButtonRole.DestructiveRole)
            cancel_button = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(cancel_button)
            box.exec()
            clicked = box.clickedButton()
            if clicked not in (entry_button, files_button):
                return
            delete_file = clicked is files_button
        else:
            from ytdl_studio.ui.dialogs import confirm

            if not confirm(
                self, "Remove download",
                f"Remove “{truncate(task.display_title, 60)}” from history? No output files remain on disk.",
                confirm_text="Remove entry",
            ):
                return
            delete_file = False
        try:
            ok, message = self._app.downloads.delete_history(task_id, delete_file=delete_file)
        except Exception as exc:  # noqa: BLE001
            self._app.events.notification.emit("warning", "Could not remove history entry", str(exc))
            return
        if ok:
            self._app.events.notification.emit("success", "History updated", message)
        else:
            self._app.events.notification.emit("warning", "History was not removed", message)
        self.refresh()

    def _clear_history(self) -> None:
        from ytdl_studio.ui.dialogs import confirm

        tasks = self._app.download_repo.list_history(HistoryFilter(statuses=_TERMINAL))
        if not tasks:
            return
        if not confirm(
            self, "Clear history",
            f"Remove all {len(tasks)} history record(s)? Downloaded files on disk are kept; only the history entries are deleted.",
            confirm_text=f"Remove {len(tasks)} entries", destructive=True,
        ):
            return
        removed = 0
        failed = 0
        for task in tasks:
            try:
                ok, _message = self._app.downloads.delete_history(task.id, delete_file=False)
            except Exception:  # noqa: BLE001
                ok = False
            if ok:
                removed += 1
            else:
                failed += 1
        level = "success" if failed == 0 else "warning"
        text = f"Removed {removed} history entr{'y' if removed == 1 else 'ies'}."
        if failed:
            text += f" {failed} could not be removed."
        self._app.events.notification.emit(level, "History cleared", text)
        self.refresh()

    def _export(self, fmt: str) -> None:
        if fmt not in EXPORT_FORMATS:
            return
        tasks = self._tasks
        if not tasks:
            return
        default_dir = Path(self._app.settings.get_str("download.directory")).expanduser()
        suggested = default_dir / f"ytdl-studio-history.{fmt}"
        selected_filter = "JSON files (*.json)" if fmt == "json" else "CSV files (*.csv)"
        path, chosen_filter = QFileDialog.getSaveFileName(
            self, f"Export history as {fmt.upper()}", str(suggested),
            "JSON files (*.json);;CSV files (*.csv)", selected_filter,
        )
        if not path:
            return
        chosen = Path(path)
        if not chosen.suffix:
            chosen = chosen.with_suffix(".json" if "json" in chosen_filter.lower() else f".{fmt}")
        try:
            written = self._app.export_service.export_history(tasks, chosen, fmt)
        except Exception as exc:  # noqa: BLE001
            self._app.events.notification.emit("error", "Export failed", str(exc))
            return
        self._app.events.notification.emit(
            "success", "History exported",
            f"{len(tasks)} record(s) written to {written}",
        )
