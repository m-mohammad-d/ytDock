from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.core.config import SUPPORTED_AUDIO_FORMATS
from ytdl_studio.core.exceptions import YtdlStudioError
from ytdl_studio.downloads.format_selector import (
    FormatCatalog,
    FormatPreferences,
    build_format_catalog,
    normalize_resolution,
    supports_embedded_thumbnail,
)
from ytdl_studio.downloads.models import DownloadOptions, SubtitleOptions
from ytdl_studio.downloads.models import DownloadStatus as Status
from ytdl_studio.ui.components.common import (
    EmptyState,
    IconButton,
    PageHeader,
    SearchInput,
    ThumbnailWidget,
    card,
    label,
)
from ytdl_studio.ui.desktop import open_containing_folder, open_local_path
from ytdl_studio.utils.formatting import (
    format_bytes,
    format_eta,
    format_speed,
    format_timestamp,
)
from ytdl_studio.utils.validation import is_valid_url


def line(parent, *widgets):
    layout = QHBoxLayout()
    layout.setSpacing(8)
    for widget in widgets:
        if widget is None:
            layout.addStretch()
        else:
            layout.addWidget(widget)
    parent.addLayout(layout)
    return layout


def combo(name, items):
    box = QComboBox()
    box.setAccessibleName(name)
    box.addItems(items)
    return box


def flexible(widget):
    widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return widget


def confirm(parent, title, message):
    return (
        QMessageBox.question(
            parent,
            title,
            message,
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        == QMessageBox.Yes
    )


class Composer(QWidget):
    def __init__(self, app, theme):
        super().__init__()
        self.app = app
        self.request = None
        self._inspect_url = ""
        self.meta = None
        self._catalog = FormatCatalog()
        self._quality_key = "best"
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.url = QLineEdit()
        self.url.setPlaceholderText("Paste a video or playlist URL...")
        self.url.setAccessibleName("Video or playlist URL")
        self.url.setClearButtonEnabled(True)
        self.url.setMinimumHeight(44)
        paste = IconButton("Paste", "copy", theme)
        paste.clicked.connect(self.paste)
        self.analyze = IconButton(
            "Analyze", "search", theme, variant="primary", color_key="on_accent"
        )
        self.analyze.clicked.connect(self.inspect)
        self.url.returnPressed.connect(self.inspect)
        line(layout, self.url, paste, self.analyze)
        self.error = label("", "danger", wrap=True)
        self.error.setTextFormat(Qt.PlainText)
        self.details = IconButton("Technical details", "info", theme, variant="ghost")
        self.details.clicked.connect(self.show_error)
        line(layout, self.error, self.details)
        self.preview = card()
        layout.addWidget(self.preview)
        body = QVBoxLayout(self.preview)
        body.setContentsMargins(16, 16, 16, 16)
        body.setSpacing(12)
        self.image = ThumbnailWidget(app.thumbnails, theme, 144, 81)
        self.title = flexible(label("", "section", wrap=True))
        self.title.setTextFormat(Qt.PlainText)
        self.summary = flexible(label("", "muted", wrap=True))
        self.summary.setTextFormat(Qt.PlainText)
        text = QVBoxLayout()
        text.addStretch()
        text.addWidget(self.title)
        text.addWidget(self.summary)
        text.addStretch()
        line(body, self.image).addLayout(text, 1)
        self.kind = combo("Format", ["Video", "Audio"])
        self.quality = combo("Quality", [])
        self.options = IconButton("Options", "sliders", theme, variant="ghost")
        self.options.setCheckable(True)
        self.submit = IconButton(
            "Download", "download", theme, variant="primary", color_key="on_accent"
        )
        self.submit.clicked.connect(self.download)
        line(body, self.kind, self.quality, self.options, None, self.submit)
        extra = QWidget()
        row = QHBoxLayout(extra)
        row.setContentsMargins(0, 0, 0, 0)
        self.subs = QCheckBox("Subtitles")
        self.metadata = QCheckBox("Embed metadata")
        self.cover = QCheckBox("Embed thumbnail")
        for w in (self.subs, self.metadata, self.cover):
            row.addWidget(w)
        extra.hide()
        self.options.toggled.connect(extra.setVisible)
        body.addWidget(extra)
        self.hint = label("", "muted", wrap=True)
        body.addWidget(self.hint)
        self.kind.currentTextChanged.connect(self.formats)
        self.quality.currentIndexChanged.connect(self._on_quality_changed)
        app.ffmpeg.changed.connect(self.formats)
        app.metadata_extractor.finished.connect(self.ready)
        app.metadata_extractor.failed.connect(self.failed)
        self.url.textChanged.connect(self.reset)
        self.reset()

    def paste(self):
        if not self.request:
            self.url.setText(QApplication.clipboard().text().strip())
            self.url.setFocus()

    def reset(self):
        if self.request:
            self.app.metadata_extractor.cancel(self.request)
            self.request = None
            self.busy(False)
        self._inspect_url = ""
        self.meta = None
        self._catalog = FormatCatalog()
        self._quality_key = "best"
        if hasattr(self, "quality"):
            self.quality.blockSignals(True)
            self.quality.clear()
            self.quality.blockSignals(False)
        self.preview.hide()
        self.error.hide()
        self.details.hide()
        self.analyze.setEnabled(bool(self.url.text().strip()))

    def problem(self, message, detail=""):
        self.error.setText(message)
        self.error.show()
        self.detail = detail
        self.details.setVisible(bool(detail))

    def show_error(self):
        box = QMessageBox(self)
        box.setTextFormat(Qt.PlainText)
        box.setText(self.error.text())
        box.setDetailedText(self.detail)
        box.exec()

    def busy(self, value):
        self.url.setReadOnly(value)
        self.analyze.setEnabled(not value)
        self.analyze.setText("Analyzing…" if value else "Analyze")

    def inspect(self):
        if self.request:
            return
        self.reset()
        url = self.url.text().strip()
        if not is_valid_url(url):
            return self.problem("Enter a valid video or playlist URL.")
        if not self.app.ytdlp.info.available:
            return self.problem("Set up yt-dlp in Settings → Dependencies.")
        self._inspect_url = url
        try:
            self.request = self.app.start_metadata_extraction(url)
        except YtdlStudioError as exc:
            self._inspect_url = ""
            return self.problem(exc.message)
        if self.request:
            self.busy(True)
        else:
            self._inspect_url = ""
            self.problem("Could not start analysis. Check your engine settings.")

    def failed(self, key, error):
        if key != self.request:
            return
        self.request = None
        self._inspect_url = ""
        self.busy(False)
        self.problem(
            getattr(error, "message", "Could not analyze this link."),
            getattr(error, "detail", ""),
        )

    def ready(self, key, meta):
        if key != self.request:
            return
        self.request = None
        self.busy(False)
        if self._inspect_url and self.url.text().strip() != self._inspect_url:
            # Never let a stale result overwrite a URL that has changed.
            self._inspect_url = ""
            return
        self.meta = meta
        self.image.set_media(meta.thumbnail_url)
        duration = (
            f"{meta.playlist_count or 'Multiple'} videos"
            if meta.is_playlist
            else meta.duration_label
        )
        self.title.setText(meta.title)
        summary = f"{meta.platform_label}   ·   {meta.uploader_label}   ·   {duration}"
        if meta.formats:
            summary += f"   ·   {len(meta.formats)} format" + (
                "s" if len(meta.formats) > 1 else ""
            )
        sizes = [
            f.filesize
            for f in meta.formats
            if f.filesize and f.has_video and f.has_audio
        ]
        if sizes:
            summary += f"   ·   From {format_bytes(min(sizes))}"
        self.summary.setText(summary)
        self.subs.setVisible(bool(meta.all_subtitle_languages))
        self.subs.setChecked(False)
        video = not meta.formats or any(
            f.has_video or f.kind == "Unknown" for f in meta.formats
        )
        self.kind.setEnabled(video)
        self.kind.setCurrentText(
            self.app.settings.get_str("download.kind") if video else "Audio"
        )
        self.formats()
        self.preview.show()

    def formats(self):
        if not self.meta:
            return
        settings = self.app.settings
        old_key = self._quality_key
        was_loaded = bool(self._catalog.choices)
        self.quality.blockSignals(True)
        self.quality.clear()
        if self.kind.currentIndex():
            self._catalog = FormatCatalog()
            self._quality_key = ""
            self.quality.addItem("Best available", "best")
            for fmt in SUPPORTED_AUDIO_FORMATS:
                if fmt == "best":
                    continue
                if not self.app.ffmpeg.info.supports_audio_format(fmt):
                    continue
                self.quality.addItem(fmt.upper(), fmt)
            desired = settings.get_str("download.audio_format", "mp3").lower()
            index = self.quality.findData(desired)
            self.quality.setCurrentIndex(max(index, 0))
        else:
            ffmpeg = self.app.ffmpeg.info.available
            catalog = build_format_catalog(
                self.meta.formats, ffmpeg_available=ffmpeg
            )
            self._catalog = catalog
            for choice in catalog.choices:
                if choice.category == "audio":
                    continue
                if choice.category == "other" and choice.media_kind == "audio_only":
                    continue
                if choice.category == "best":
                    text = "Best available"
                elif choice.category == "video":
                    text = choice.label
                else:
                    text = f"{choice.label}"
                if choice.detail:
                    text = f"{text} — {choice.detail}"
                self.quality.addItem(text, choice.key)
            if not catalog.choices:
                self.quality.addItem("Best available", "best")
            target_key = old_key if catalog.choice_for_key(old_key) is not None else None
            if target_key is None:
                preferred = normalize_resolution(
                    settings.get_str("download.quality", "Best available")
                )
                preferred_key = f"height:{preferred}" if preferred else "best"
                if catalog.choice_for_key(preferred_key) is not None:
                    target_key = preferred_key
            if target_key is None:
                default_key = (
                    catalog.default_choice.key
                    if catalog.default_choice is not None
                    else "best"
                )
                target_key = default_key
                if was_loaded and old_key and old_key != "best":
                    message = (
                        "The previously selected format is not available for this link. "
                        "Switched to Best available."
                    )
                    self.app.events.notification.emit(
                        "info", "Quality selection updated", message
                    )
            index = self.quality.findData(target_key)
            self.quality.setCurrentIndex(max(index, 0))
            self._quality_key = str(self.quality.currentData() or "best")
        self.quality.blockSignals(False)
        self._quality_key = str(self.quality.currentData() or self._quality_key)
        self.validate()

    def _on_quality_changed(self, *_args):
        self._quality_key = str(self.quality.currentData() or "")
        self.validate()

    def _current_selector(self) -> str:
        ffmpeg = self.app.ffmpeg.info.available
        if self.kind.currentIndex():
            return "ba/b"
        choice = self._catalog.choice_for_key(self._quality_key)
        if choice is not None:
            return choice.selector
        if self._quality_key.startswith("height:"):
            height = normalize_resolution(self._quality_key.split(":", 1)[1])
            if height:
                return FormatPreferences(
                    mode="resolution", resolution=height
                ).build_selector(ffmpeg_available=ffmpeg)
        return FormatPreferences(mode="best").build_selector(ffmpeg_available=ffmpeg)

    def validate(self):
        if not self.meta:
            return
        ff = self.app.ffmpeg.info.available
        self.metadata.setEnabled(ff)
        q = self.quality.currentText()
        self.cover.setEnabled(
            ff
            and bool(self.meta.thumbnail_url)
            and supports_embedded_thumbnail(q)
            and bool(self.kind.currentIndex())
        )
        self.submit.setEnabled(
            bool(q) and bool(self.quality.currentData()) and (ff or not self.kind.currentIndex())
        )
        self.hint.setVisible(not ff)
        self.hint.setText(
            "Set up FFmpeg in Settings for audio extraction, merging and embedding."
        )

    def download(self):
        s = self.app.settings
        folder = s.get_str("download.directory")
        if s.get_bool("download.ask"):
            folder = QFileDialog.getExistingDirectory(self, "Save download", folder)
            if not folder:
                return
        audio = bool(self.kind.currentIndex())
        q = str(self.quality.currentData() or "best")
        selector = self._current_selector()
        languages = self.meta.all_subtitle_languages
        preferred = s.get_str("download.subtitle_languages").split(",")
        selected = [lang for lang in preferred if lang in languages] or list(
            languages[:1]
        )
        subs = self.subs.isChecked()
        opts = DownloadOptions(
            output_dir=folder,
            format_selector=selector,
            audio_only=audio,
            audio_format=q.lower() if audio else "best",
            audio_quality=s.get_str("download.audio_quality"),
            embed_metadata=self.metadata.isEnabled() and self.metadata.isChecked(),
            embed_thumbnail=self.cover.isEnabled() and self.cover.isChecked(),
            subtitles=SubtitleOptions(
                write_subs=subs,
                write_auto_subs=subs
                and any(lang not in self.meta.subtitle_languages for lang in selected),
                languages=",".join(selected),
            ),
        )
        url = self.url.text().strip()
        try:
            if self.app.downloads.enqueue([url], opts, metadata={url: self.meta}):
                self.url.clear()
        except YtdlStudioError as exc:
            self.problem(exc.message)


class TaskRow(QWidget):
    def __init__(self, page, task):
        super().__init__()

        self.page = page
        self.task = task
        theme = page.theme
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        panel = card()
        panel.setObjectName("TaskPanel")
        panel.setFocusPolicy(Qt.StrongFocus)
        layout.addWidget(panel)
        row = QHBoxLayout(panel)
        row.setContentsMargins(14, 14, 14, 14)
        row.setSpacing(12)
        self.image = ThumbnailWidget(page.app.thumbnails, theme, 112, 63)
        row.addWidget(self.image)
        body = QVBoxLayout()
        row.addLayout(body, 1)
        self.title = flexible(label("", "section"))
        self.info = flexible(label("", "muted"))
        self.status = label("", "success" if page.completed else "muted")
        for w in (self.title, self.info):
            w.setTextFormat(Qt.PlainText)
        line(body, self.title, self.status).setStretch(0, 1)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(5)
        body.addWidget(self.bar)
        body.addWidget(self.info)
        manager = page.app.downloads

        def button(name, icon, action):
            b = IconButton(
                "", icon, theme, variant="ghost", icon_only=True, tooltip=name
            )
            b.setAccessibleName(name)
            b.clicked.connect(lambda: self.run(action))
            row.addWidget(b)

        if page.completed:
            button(
                "Open file",
                "external",
                lambda: (
                    open_local_path(task.primary_output)
                    if task.primary_output
                    else (False, "No output file was recorded.")
                ),
            )
            button(
                "Open containing folder",
                "folder",
                lambda: (
                    open_containing_folder(task.primary_output)
                    if task.primary_output
                    else open_local_path(task.output_dir)
                ),
            )
        elif task.status in (Status.FAILED, Status.CANCELLED):
            button("Retry", "rotate", lambda: manager.retry_task(task.id))
        elif task.status == Status.PAUSED:
            button("Resume", "play", lambda: manager.resume_task(task.id))
        elif task.status == Status.DOWNLOADING:
            button("Pause", "pause", lambda: manager.pause_task(task.id))
        terminal = task.status.is_terminal
        button(
            "Remove from history" if terminal else "Cancel download",
            "trash" if terminal else "x",
            self.remove,
        )
        self.refresh(task)

    def run(self, action):
        try:
            result = action()
            if isinstance(result, tuple) and not result[0]:
                QMessageBox.warning(self, "Action unavailable", result[1])
        except YtdlStudioError as exc:
            QMessageBox.warning(self, "Action unavailable", exc.message)

    def remove(self):
        manager = self.page.app.downloads
        task = self.task
        if task.status.is_terminal:
            if confirm(self, "Remove from history?", "Downloaded files will be kept."):
                return manager.delete_history(task.id)
        elif confirm(self, "Cancel download?", task.display_title):
            manager.cancel_task(task.id)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window().open_details(self.task.id)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Delete:
            self.run(self.remove)
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.window().open_details(self.task.id)
        else:
            super().keyPressEvent(event)

    def refresh(self, t):
        self.task = t
        self.title.setText(t.display_title)
        self.title.setToolTip(t.display_title)
        if self.image.property("source") != t.thumbnail_url:
            self.image.setProperty("source", t.thumbnail_url)
            self.image.set_media(t.thumbnail_url, t.media_kind)
        self.status.setText(t.status.label)
        self.bar.setVisible(
            t.status
            in (Status.DOWNLOADING, Status.PAUSED, Status.PROCESSING, Status.EXTRACTING)
        )
        self.bar.setMaximum(
            0 if t.status in (Status.PROCESSING, Status.EXTRACTING) else 100
        )
        self.bar.setValue(int(t.progress))
        info = t.uploader or t.extractor
        if t.items:
            done = sum(1 for item in t.items if item.status == Status.COMPLETED)
            failed = sum(1 for item in t.items if item.status == Status.FAILED)
            if t.status == Status.COMPLETED:
                self.status.setText(
                    "Completed with errors" if failed else "Completed"
                )
                info = (
                    f"{done}/{len(t.items)} items completed"
                    + (f"   ·   {failed} failed" if failed else "")
                    + f"   ·   {format_bytes(t.total_bytes or t.downloaded_bytes)}   ·   {format_timestamp(t.completed_at)}"
                )
            elif t.status == Status.FAILED:
                info = t.error or "Playlist download failed. See diagnostics for details."
            elif t.status == Status.CANCELLED:
                info = t.error or "Cancelled by user."
            else:
                current = t.items[min(max((t.current_item or 1) - 1, 0), len(t.items) - 1)]
                self.status.setText(
                    f"{t.status.label} · item {min(t.current_item or 1, len(t.items))}/{len(t.items)}"
                )
                info = f"Item {current.index}: {current.display_title}"
                if current.status == Status.DOWNLOADING or current.progress:
                    info += f"   ·   {current.progress:.0f}%"
        elif t.status == Status.COMPLETED:
            info = f"{t.effective_file_type.upper()}   ·   {format_bytes(t.total_bytes or t.downloaded_bytes)}   ·   {format_timestamp(t.completed_at)}"
        elif t.status in (Status.DOWNLOADING, Status.PAUSED):
            self.status.setText(f"{t.progress:.0f}%")
            info = f"{t.status.label}   ·   {format_bytes(t.downloaded_bytes)} / {format_bytes(t.total_bytes)}"
            if t.status == Status.DOWNLOADING:
                info += f"   ·   {format_speed(t.speed)}   ·   ETA {format_eta(t.eta)}"
        elif t.status == Status.FAILED:
            info = t.error or "Download interrupted. Try again."
        self.info.setText(info)
        self.info.setToolTip(info)


class Downloads(QWidget):
    def __init__(self, app, theme, completed=False):
        super().__init__()
        self.app, self.theme, self.completed = app, theme, completed
        self.rows = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 28, 28, 24)
        layout.setSpacing(18)
        if completed:
            layout.addWidget(
                PageHeader(
                    "Completed", "Open files or manage your download history.", theme
                )
            )
            self.search = SearchInput(theme, "Search completed downloads")
            self.sort = combo("Sort by", ["Newest first", "Oldest first", "Name"])
            line(layout, self.search, self.sort)
            self.search.textChanged.connect(self.render)
            self.sort.currentIndexChanged.connect(self.render)
        else:
            layout.addWidget(
                PageHeader(
                    "Downloads",
                    "Download video or audio from a video or playlist link.",
                    theme,
                )
            )
            self.composer = Composer(app, theme)
            layout.addWidget(self.composer)
            layout.addWidget(label("Download queue", "section"))
        self.results = QVBoxLayout()
        self.results.setSpacing(8)
        layout.addLayout(self.results)
        self.empty = EmptyState(
            theme,
            "check_circle" if completed else "download",
            "No completed downloads" if completed else "No downloads yet",
            "Your completed downloads will appear here."
            if completed
            else "Paste a URL above to get started.",
        )
        self.no_match = EmptyState(
            theme, "search", "No matching downloads found.", "Try another title."
        )
        layout.addWidget(self.empty, 1)
        layout.addWidget(self.no_match, 1)
        layout.addStretch()
        app.events.download_updated.connect(self.changed)
        app.events.download_added.connect(self.changed)
        app.events.download_removed.connect(self.removed)
        self.render()

    def removed(self, key):
        row = self.rows.pop(key, None)
        if row:
            self.results.removeWidget(row)
            row.hide()
            row.deleteLater()
        if not self.rows:
            self.render()

    def changed(self, t):
        row = self.rows.get(t.id)
        if row and row.task.status == t.status:
            row.refresh(t)
        elif row or (t.status == Status.COMPLETED) == self.completed:
            self.render()

    def render(self):
        tasks = [
            t
            for t in self.app.downloads.all_tasks()
            if (t.status == Status.COMPLETED) == self.completed
        ]
        self.empty.setVisible(not tasks)
        count = len(tasks)
        if self.completed:
            query = self.search.text().strip().casefold()
            tasks = [t for t in tasks if query in t.display_title.casefold()]
            if self.sort.currentIndex() == 2:
                tasks.sort(key=lambda t: t.display_title.casefold())
            else:
                tasks.sort(
                    key=lambda t: str(t.completed_at or t.created_at),
                    reverse=self.sort.currentIndex() == 0,
                )
        else:
            tasks.sort(
                key=lambda t: (
                    t.status.is_terminal,
                    t.status == Status.PENDING,
                    t.queue_position,
                )
            )
        self.no_match.setVisible(bool(count and not tasks))
        previous = self.rows
        self.rows = {}
        for index, task in enumerate(tasks):
            row = previous.get(task.id)
            if row and row.task.status == task.status:
                previous.pop(task.id)
                if row.task != task:
                    row.refresh(task)
            else:
                row = TaskRow(self, task)
            self.rows[task.id] = row
            if self.results.indexOf(row) != index:
                self.results.insertWidget(index, row)
        for row in previous.values():
            self.results.removeWidget(row)
            row.hide()
            row.deleteLater()
