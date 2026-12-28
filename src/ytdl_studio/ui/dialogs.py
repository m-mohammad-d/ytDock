"""Dialogs: task details with live logs and command preview, plus confirm helpers."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.downloads.models import DownloadStatus, DownloadTask
from ytdl_studio.engine.error_classifier import classify_error
from ytdl_studio.ui.components.common import (
    Badge,
    IconButton,
    ThumbnailWidget,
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
from ytdl_studio.utils.formatting import (
    format_bytes,
    format_duration,
    format_eta,
    format_speed,
    format_timestamp,
)


def confirm(
    parent: QWidget,
    title: str,
    text: str,
    *,
    confirm_text: str = "Confirm",
    destructive: bool = False,
) -> bool:
    """Styled confirmation dialog; returns True only for an explicit confirm."""

    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Icon.Warning if destructive else QMessageBox.Icon.Question)
    box.setText(title)
    box.setInformativeText(text)
    confirm = box.addButton(confirm_text, QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    if destructive:
        confirm.setProperty("variant", "danger")
    else:
        confirm.setProperty("variant", "primary")
    box.exec()
    return box.clickedButton() is confirm


class TaskDetailDialog(QDialog):
    """Inspect one download: metadata, live log tail, command preview, actions."""

    def __init__(
        self,
        app: ApplicationContext,
        theme: ThemeManager,
        task_id: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._app = app
        self._theme = theme
        self._task_id = task_id
        self._task: DownloadTask | None = app.downloads.get_task(task_id)
        self.setWindowTitle("Download details")
        self.setModal(False)
        self.resize(820, 680)
        self.setMinimumSize(680, 540)
        self._build()
        self._connect()
        if self._task is not None:
            self._refresh(self._task)
        self._load_logs()

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QFrame()
        header.setObjectName("DialogHeader")
        head_layout = QHBoxLayout(header)
        head_layout.setContentsMargins(22, 18, 18, 16)
        head_layout.setSpacing(14)
        self.thumb = ThumbnailWidget(self._app.thumbnails, self._theme, 148, 84, radius=11)
        head_layout.addWidget(self.thumb, 0, Qt.AlignmentFlag.AlignTop)
        title_col = QVBoxLayout()
        title_col.setSpacing(5)
        self.title_label = label("Untitled", "h2", wrap=True)
        self.title_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        title_col.addWidget(self.title_label)
        badges = QHBoxLayout()
        badges.setSpacing(6)
        self.status_badge = Badge("", "muted")
        self.kind_badge = Badge("", "muted")
        self.extra_badge = Badge("", "muted")
        badges.addWidget(self.status_badge)
        badges.addWidget(self.kind_badge)
        badges.addWidget(self.extra_badge)
        badges.addStretch(1)
        title_col.addLayout(badges)
        self.url_label = label("", "faint", wrap=True)
        self.url_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        title_col.addWidget(self.url_label)
        title_col.addStretch(1)
        head_layout.addLayout(title_col, 1)
        root.addWidget(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("PageScrollContent")
        body = QVBoxLayout(content)
        body.setContentsMargins(22, 18, 22, 20)
        body.setSpacing(14)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        # Progress card
        progress_card = card()
        pl = QVBoxLayout(progress_card)
        pl.setContentsMargins(16, 14, 16, 14)
        pl.setSpacing(8)
        prow = QHBoxLayout()
        self.progress_label = label("", "muted", wrap=True)
        self.percent_label = label("", "h3")
        prow.addWidget(self.progress_label, 1)
        prow.addWidget(self.percent_label, 0, Qt.AlignmentFlag.AlignRight)
        pl.addLayout(prow)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setTextVisible(False)
        pl.addWidget(self.progress_bar)
        self.error_banner = QFrame()
        self.error_banner.setProperty("role", "banner")
        self.error_banner.setProperty("tone", "danger")
        eb = QVBoxLayout(self.error_banner)
        eb.setContentsMargins(12, 10, 12, 10)
        eb.setSpacing(3)
        self.error_title = label("", "h3", wrap=True)
        self.error_message = label("", "muted", wrap=True)
        self.error_message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.error_hint = label("", "faint", wrap=True)
        eb.addWidget(self.error_title)
        eb.addWidget(self.error_message)
        eb.addWidget(self.error_hint)
        pl.addWidget(self.error_banner)
        body.addWidget(progress_card)

        # Per-item playlist statuses
        self.items_card = card()
        il = QVBoxLayout(self.items_card)
        il.setContentsMargins(16, 14, 16, 14)
        il.setSpacing(8)
        il.addWidget(label("Playlist items", "h3"))
        self.items_container = QVBoxLayout()
        self.items_container.setSpacing(6)
        il.addLayout(self.items_container)
        self.items_card.hide()
        body.addWidget(self.items_card)

        # Details grid
        details_card = card()
        dl = QVBoxLayout(details_card)
        dl.setContentsMargins(16, 14, 16, 14)
        dl.setSpacing(8)
        dl.addWidget(label("Details", "h3"))
        self.details_grid = QGridLayout()
        self.details_grid.setHorizontalSpacing(18)
        self.details_grid.setVerticalSpacing(6)
        self.details_grid.setColumnStretch(1, 1)
        dl.addLayout(self.details_grid)
        body.addWidget(details_card)

        # Output files
        self.files_card = card()
        fl = QVBoxLayout(self.files_card)
        fl.setContentsMargins(16, 14, 16, 14)
        fl.setSpacing(8)
        fhead = QHBoxLayout()
        fhead.addWidget(label("Output files", "h3"), 1)
        self.open_file_button = IconButton("Open file", "external", self._theme, color_key="accent", variant="link")
        self.open_file_button.clicked.connect(self._open_file)
        self.open_folder_button = IconButton("Open folder", "folder", self._theme, color_key="accent", variant="link")
        self.open_folder_button.clicked.connect(self._open_folder)
        fhead.addWidget(self.open_file_button)
        fhead.addWidget(self.open_folder_button)
        fl.addLayout(fhead)
        self.files_container = QVBoxLayout()
        self.files_container.setSpacing(4)
        fl.addLayout(self.files_container)
        body.addWidget(self.files_card)

        # Command preview
        cmd_card = card()
        cl = QVBoxLayout(cmd_card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(8)
        chead = QHBoxLayout()
        chead.addWidget(label("Command preview (credentials redacted)", "h3"), 1)
        self.copy_cmd_button = IconButton("Copy", "copy", self._theme, color_key="text_muted", variant="ghost")
        self.copy_cmd_button.clicked.connect(self._copy_command)
        chead.addWidget(self.copy_cmd_button)
        cl.addLayout(chead)
        self.command_label = QLabel("")
        self.command_label.setObjectName("PreviewCode")
        self.command_label.setWordWrap(True)
        self.command_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        cl.addWidget(self.command_label)
        self.command_note = label(
            "Rebuilt from the saved task options and current global settings. Values are masked, never executed from here.",
            "faint", wrap=True,
        )
        cl.addWidget(self.command_note)
        body.addWidget(cmd_card)

        # Logs
        log_card = card()
        ll = QVBoxLayout(log_card)
        ll.setContentsMargins(16, 14, 16, 14)
        ll.setSpacing(8)
        lhead = QHBoxLayout()
        lhead.addWidget(label("Diagnostics / session log", "h3"), 1)
        self.log_count = label("", "faint")
        lhead.addWidget(self.log_count)
        ll.addLayout(lhead)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setProperty("mono", "true")
        self.log_view.setMinimumHeight(170)
        self.log_view.setPlaceholderText("Raw yt-dlp output, warnings, errors and per-item diagnostics appear here.")
        self.log_view.setMaximumBlockCount(1500)
        ll.addWidget(self.log_view)
        self._log_count = 0
        body.addWidget(log_card)
        body.addStretch(1)

        # Footer
        footer = QWidget()
        fl_row = QHBoxLayout(footer)
        fl_row.setContentsMargins(22, 12, 22, 14)
        fl_row.setSpacing(8)
        self.footer_note = label("", "faint", wrap=True)
        fl_row.addWidget(self.footer_note, 1)
        close_button = QPushButton("Close")
        close_button.setProperty("variant", "primary")
        close_button.clicked.connect(self.close)
        fl_row.addWidget(close_button)
        root.addWidget(footer)

    # ----------------------------------------------------------------- signals
    def _connect(self) -> None:
        bus = self._app.events
        bus.download_updated.connect(self._on_updated)
        bus.download_removed.connect(self._on_removed)
        bus.task_log.connect(self._on_log)

    def _on_updated(self, task: DownloadTask) -> None:
        if task.id != self._task_id:
            return
        self._task = task
        self._refresh(task)

    def _on_removed(self, task_id: str) -> None:
        if task_id == self._task_id:
            self.close()

    def _on_log(self, task_id: str, stream: str, line: str) -> None:
        if task_id == self._task_id:
            self._append_log(line)

    # ---------------------------------------------------------------- refresh
    def refresh_now(self) -> None:
        """Re-read the latest task snapshot (used when the dialog is re-focused)."""

        task = self._app.downloads.get_task(self._task_id)
        if task is not None:
            self._task = task
            self._refresh(task)

    def _refresh(self, task: DownloadTask) -> None:
        self.title_label.setText(task.display_title)
        self.title_label.setToolTip(task.title or task.url)
        self.url_label.setText(task.url)
        self.status_badge.set_state(task.status.label, status_tone(task.status))
        self.thumb.set_media(task.thumbnail_url, task.media_kind)
        self.kind_badge.set_state(
            "Audio" if task.media_kind == "audio" else "Video",
            "purple" if task.media_kind == "audio" else "accent",
        )
        if task.total_items and task.total_items > 1:
            self.extra_badge.set_state(f"Playlist · {task.current_item or 1}/{task.total_items}", "info")
            self.extra_badge.show()
        else:
            self.extra_badge.hide()
        if task.retry_count:
            self.extra_badge.set_state(f"Retry {task.retry_count}", "warning")
            self.extra_badge.show()

        self._refresh_progress(task)
        self._refresh_items(task)
        self._refresh_details(task)
        self._refresh_files(task)
        self._refresh_command(task)

    def _refresh_progress(self, task: DownloadTask) -> None:
        status = task.status
        if status == DownloadStatus.PENDING:
            self.progress_bar.setRange(0, 1000)
            self.progress_bar.setValue(0)
            self.percent_label.setText("Queued")
            self.progress_label.setText(f"Waiting for a free slot · position {task.queue_position + 1} in queue")
        elif status.is_active or status == DownloadStatus.PAUSED:
            percent = max(0.0, min(100.0, float(task.progress or 0.0)))
            self.progress_bar.setRange(0, 1000)
            self.progress_bar.setValue(int(percent * 10))
            self.percent_label.setText(f"{percent:.1f}%")
            parts: list[str] = []
            if task.total_bytes:
                parts.append(f"{format_bytes(task.downloaded_bytes)} / {format_bytes(task.total_bytes)}")
            elif task.downloaded_bytes:
                parts.append(format_bytes(task.downloaded_bytes))
            if task.speed:
                parts.append(format_speed(task.speed))
            if task.eta is not None and status != DownloadStatus.PAUSED:
                parts.append(f"ETA {format_eta(task.eta)}")
            if task.total_items and task.total_items > 1:
                parts.append(f"item {task.current_item or 1} of {task.total_items}")
            if status == DownloadStatus.PAUSED:
                parts.append("process suspended")
            self.progress_label.setText(" · ".join(parts) or status.label)
            if status == DownloadStatus.PROCESSING:
                self.percent_label.setText("Processing")
            elif status == DownloadStatus.EXTRACTING:
                self.percent_label.setText("Extracting")
        elif status == DownloadStatus.COMPLETED:
            self.progress_bar.setRange(0, 1000)
            self.progress_bar.setValue(1000)
            self.percent_label.setText("100%")
            parts = []
            size = task.downloaded_bytes or (task.total_bytes or 0)
            if size:
                parts.append(f"{format_bytes(size)} downloaded")
            if task.completed_at:
                parts.append(f"finished {format_timestamp(task.completed_at)}")
            self.progress_label.setText(" · ".join(parts) or "Completed")
            self.progress_bar.setProperty("variant", "success")
        elif status == DownloadStatus.FAILED:
            self.percent_label.setText("Failed")
            self.progress_label.setText(task.error or "yt-dlp reported an error.")
        else:  # cancelled
            self.progress_label.setText(task.error or "Cancelled before completion.")
            self.percent_label.setText("Cancelled")

        variant = {DownloadStatus.FAILED: "danger", DownloadStatus.CANCELLED: "warning", DownloadStatus.PAUSED: "warning"}.get(status, "")
        if status == DownloadStatus.COMPLETED:
            variant = "success"
        if variant != (self.progress_bar.property("variant") or ""):
            self.progress_bar.setProperty("variant", variant)
            self.progress_bar.style().unpolish(self.progress_bar)
            self.progress_bar.style().polish(self.progress_bar)

        # Error banner
        if status == DownloadStatus.FAILED:
            info = classify_error(task.error or "yt-dlp reported an error.", exit_code=None)
            self.error_title.setText(info.title)
            self.error_message.setText(info.message)
            self.error_hint.setText(info.hint)
            self.error_banner.show()
            self.progress_label.setText(f"{format_bytes(task.downloaded_bytes)} downloaded before the failure.")
        elif status == DownloadStatus.CANCELLED and task.error:
            self.error_title.setText("Download cancelled")
            self.error_message.setText(task.error)
            self.error_hint.setText("Use Retry to start this task again; resumed files keep their partial data.")
            self.error_banner.show()
        elif status == DownloadStatus.COMPLETED and task.error_code == "partial_failure":
            self.error_title.setText("Playlist finished with errors")
            self.error_message.setText(task.error or "Some playlist items could not be downloaded.")
            self.error_hint.setText("Successful items were kept. Open Diagnostics below for raw per-item yt-dlp output, or retry the playlist.")
            self.error_banner.show()
        else:
            self.error_banner.hide()

    def _refresh_items(self, task: DownloadTask) -> None:
        while self.items_container.count():
            item = self.items_container.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if not task.items:
            self.items_card.hide()
            return
        self.items_card.show()
        total = len(task.items)
        completed = sum(1 for item in task.items if item.status == DownloadStatus.COMPLETED)
        failed = sum(1 for item in task.items if item.status == DownloadStatus.FAILED)
        summary = label(
            f"{completed} completed · {failed} failed · {total} selected",
            "faint", wrap=True,
        )
        self.items_container.addWidget(summary)
        limit = 300
        for entry in task.items[:limit]:
            row = QFrame()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(8, 5, 8, 5)
            row_layout.setSpacing(8)
            idx = label(f"{entry.index}", "field_label")
            idx.setFixedWidth(36)
            row_layout.addWidget(idx)
            text_col = QVBoxLayout()
            text_col.setSpacing(1)
            title = label(entry.display_title, "muted", wrap=True)
            title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            text_col.addWidget(title)
            detail_parts = [entry.status.label]
            if entry.progress > 0 and entry.status.is_active:
                detail_parts.append(f"{entry.progress:.0f}%")
            if entry.total_bytes and entry.status == DownloadStatus.COMPLETED:
                detail_parts.append(format_bytes(entry.total_bytes))
            if entry.error:
                detail_parts.append(entry.error)
            detail = label(" · ".join(detail_parts), "faint", wrap=True)
            detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            text_col.addWidget(detail)
            row_layout.addLayout(text_col, 1)
            tone = {
                DownloadStatus.COMPLETED: "success",
                DownloadStatus.FAILED: "danger",
                DownloadStatus.CANCELLED: "warning",
            }.get(entry.status, "muted")
            badge = Badge(entry.status.label, tone)
            row_layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            self.items_container.addWidget(row)
        if total > limit:
            self.items_container.addWidget(label(
                f"Showing the first {limit} of {total} items. See the Diagnostics log for the complete output.",
                "faint", wrap=True,
            ))

    def _refresh_details(self, task: DownloadTask) -> None:
        while self.details_grid.count():
            item = self.details_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        rows: list[tuple[str, str]] = [
            ("Status", task.status.label),
            ("URL", task.url),
            ("Extractor", task.extractor or "—"),
            ("Uploader", task.uploader or "—"),
            ("Duration", format_duration(task.duration) if task.duration else "—"),
            ("Output folder", task.output_dir or "—"),
            ("Format selector", task.options.format_selector or "—"),
            ("Created", format_timestamp(task.created_at)),
            ("Started", format_timestamp(task.started_at) if task.started_at else "—"),
            ("Finished", format_timestamp(task.completed_at) if task.completed_at else "—"),
        ]
        if task.retry_count:
            rows.insert(1, ("Automatic retries", str(task.retry_count)))
        if task.total_items and task.total_items > 1:
            rows.insert(2, ("Playlist items", f"{task.current_item or 1} of {task.total_items}"))
        for index, (name, value) in enumerate(rows):
            self.details_grid.addWidget(label(name, "field_label"), index, 0, Qt.AlignmentFlag.AlignTop)
            value_label = label(value or "—", "muted", wrap=True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.details_grid.addWidget(value_label, index, 1)

    def _refresh_files(self, task: DownloadTask) -> None:
        while self.files_container.count():
            item = self.files_container.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if not task.output_paths:
            note = "No files have been recorded for this task yet."
            if task.status.is_terminal and task.status != DownloadStatus.COMPLETED:
                note = "No output files were recorded for this task."
            self.files_container.addWidget(label(note, "faint", wrap=True))
            self.open_file_button.setVisible(False)
            self.open_folder_button.setVisible(False)
            return
        self.open_file_button.setVisible(True)
        self.open_folder_button.setVisible(True)
        for path_str in task.output_paths:
            path = Path(path_str)
            exists = path.is_file()
            row = QHBoxLayout()
            row.setSpacing(8)
            text_col = QVBoxLayout()
            text_col.setSpacing(0)
            name = label(path.name, "h3", wrap=True)
            name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            text_col.addWidget(name)
            size_text = format_bytes(path.stat().st_size) if exists else "file no longer exists on disk"
            detail = label(f"{path.parent}  ·  {size_text}", "faint", wrap=True)
            detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            text_col.addWidget(detail)
            row.addLayout(text_col, 1)
            copy_btn = IconButton("", "copy", self._theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Copy file path")
            copy_btn.clicked.connect(lambda _=False, p=path_str: copy_to_clipboard(p))
            row.addWidget(copy_btn, 0, Qt.AlignmentFlag.AlignTop)
            self.files_container.addLayout(row)

    def _refresh_command(self, task: DownloadTask) -> None:
        try:
            command = self._app.downloads.preview_command(task.url, task.options)
            self.command_label.setText(command.display())
            if task.options.raw_cli:
                self.command_note.setText(
                    "Raw CLI task: these arguments are passed verbatim with no managed progress templates or file tracking."
                )
            else:
                self.command_note.setText(
                    "Rebuilt from the saved task options and current global settings. Values are masked, never executed from here."
                )
        except Exception as exc:  # noqa: BLE001 - display only
            self.command_label.setText(f"Preview unavailable: {exc}")

    # -------------------------------------------------------------------- logs
    def _load_logs(self) -> None:
        logs = self._app.downloads.logs_for(self._task_id)
        if not logs:
            self.log_count.setText("No output yet")
            return
        for line in logs:
            self._append_log(line)

    def _append_log(self, line: str) -> None:
        self._log_count += 1
        self.log_view.appendPlainText(line)
        self.log_count.setText(f"{self._log_count} line{'s' if self._log_count != 1 else ''}")

    # ----------------------------------------------------------------- actions
    def _copy_command(self) -> None:
        copy_to_clipboard(self.command_label.text())
        self.footer_note.setText("Copied the redacted command preview to the clipboard.")

    def _open_file(self) -> None:
        if self._task is None or not self._task.output_paths:
            return
        ok, message = open_local_path(self._task.output_paths[0])
        if not ok:
            QMessageBox.information(self, "File unavailable", message)

    def _open_folder(self) -> None:
        if self._task is None or not self._task.output_paths:
            return
        target = self._task.output_paths[0] if Path(self._task.output_paths[0]).exists() else self._task.output_dir
        ok, message = open_containing_folder(target)
        if not ok:
            QMessageBox.information(self, "Folder unavailable", message)
