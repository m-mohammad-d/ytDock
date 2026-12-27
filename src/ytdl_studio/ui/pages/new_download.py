"""New Download page: link inspection, structured options, and command preview."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.core.config import (
    SUPPORTED_AUDIO_FORMATS,
    SUPPORTED_CONTAINERS,
    SUPPORTED_SUBTITLE_FORMATS,
)
from ytdl_studio.core.exceptions import ValidationError, YtdlStudioError
from ytdl_studio.downloads.format_selector import (
    FormatPreferences,
    format_selector_for_format_id,
    supports_embedded_thumbnail,
)
from ytdl_studio.downloads.models import DownloadOptions, PlaylistOptions, SubtitleOptions
from ytdl_studio.engine.error_classifier import ErrorInfo
from ytdl_studio.engine.metadata_extractor import FormatInfo, MediaMetadata
from ytdl_studio.ui.components.common import (
    Badge,
    EmptyState,
    IconButton,
    IconTile,
    PageHeader,
    ThumbnailWidget,
    card,
    hline,
    label,
)
from ytdl_studio.ui.desktop import copy_to_clipboard, open_local_path
from ytdl_studio.ui.theme import ThemeManager
from ytdl_studio.utils.formatting import format_bytes, format_count, format_duration, truncate
from ytdl_studio.utils.redaction import is_sensitive_argument_token
from ytdl_studio.utils.validation import parse_argument_string, split_urls

logger = logging.getLogger(__name__)

_AUDIO_QUALITY_CHOICES = (
    ("0", "0 — best"),
    ("1", "1 — high"),
    ("2", "2 — good"),
    ("3", "3 — medium"),
    ("4", "4"),
    ("5", "5 — standard"),
    ("6", "6"),
    ("7", "7"),
    ("8", "8"),
    ("9", "9"),
    ("10", "10 — worst"),
)
_PRESETS: tuple[tuple[str, str], ...] = (
    ("best", "Best quality"),
    ("1080", "1080p"),
    ("720", "720p"),
    ("audio", "Audio only"),
    ("custom", "Custom"),
)
_FORMAT_TOKEN_HINT = "%(title)s · %(id)s · %(ext)s · %(uploader)s · %(upload_date)s · %(resolution)s · %(playlist_index)s"


class NewDownloadPage(QWidget):
    navigate_requested = Signal(str)

    def __init__(self, app: ApplicationContext, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._app = app
        self._theme = theme
        self._metadata: MediaMetadata | None = None
        self._metadata_url = ""
        self._inspect_request_id: str | None = None
        self._inspection_url = ""
        self._valid_urls: list[str] = []
        self._invalid_urls: list[str] = []
        self._preset = "best"
        self._busy = False
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(120)
        self._preview_timer.timeout.connect(self._update_preview)
        self._build()
        self._connect_signals()
        self._apply_preset("best")
        self._refresh_ffmpeg_state()
        self._update_url_state()
        self._update_preview()
        self._theme.changed.connect(self._on_theme_changed)

    # ===================================================================== build
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("PageScrollContent")
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(16)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        root.addWidget(PageHeader(
            "New Download",
            "Inspect a link, fine-tune format and output options, then add it to the queue.",
            self._theme,
        ))
        root.addWidget(self._build_url_card())
        root.addWidget(self._build_format_row())
        root.addWidget(self._build_audio_row())
        root.addWidget(self._build_playlist_row())
        root.addWidget(self._build_advanced_card())
        root.addWidget(self._build_preview_card())
        root.addStretch(1)
        outer.addWidget(self._build_action_bar())

    # ------------------------------------------------------------- URL + metadata
    def _build_url_card(self) -> QFrame:
        frame = card()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(18, 16, 18, 18)
        layout.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(11)
        head.addWidget(IconTile("link", self._theme, color_key="accent", tile_key="accent_soft", size=38, icon_size=18))
        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        text_col.addWidget(label("Media links", "h2"))
        text_col.addWidget(label("One URL per line — videos, playlists, channels, or yt-dlp search prefixes such as ytsearch5:query.", "muted", wrap=True))
        head.addLayout(text_col, 1)
        self.inspect_button = IconButton("Inspect link", "eye", self._theme, color_key="accent", variant="secondary")
        self.inspect_button.clicked.connect(self._inspect)
        head.addWidget(self.inspect_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(head)

        self.url_edit = QPlainTextEdit()
        self.url_edit.setPlaceholderText("https://www.youtube.com/watch?v=…\nhttps://vimeo.com/…")
        self.url_edit.setFixedHeight(86)
        self.url_edit.setProperty("mono", "true")
        layout.addWidget(self.url_edit)

        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.url_status = label("Paste one or more links to begin.", "faint", wrap=True)
        foot.addWidget(self.url_status, 1)
        paste_btn = IconButton("Paste", "copy", self._theme, color_key="text_muted", variant="ghost")
        paste_btn.setToolTip("Paste the clipboard contents into the link box")
        paste_btn.clicked.connect(self._paste_url)
        clear_btn = IconButton("Clear", "x", self._theme, color_key="text_muted", variant="ghost")
        clear_btn.clicked.connect(self.url_edit.clear)
        foot.addWidget(paste_btn)
        foot.addWidget(clear_btn)
        layout.addLayout(foot)

        # Metadata panel (empty / busy / error / content states)
        self.meta_panel = QFrame()
        self.meta_panel.setProperty("role", "panel")
        meta_layout = QVBoxLayout(self.meta_panel)
        meta_layout.setContentsMargins(14, 14, 14, 14)
        meta_layout.setSpacing(10)

        self.meta_idle = QWidget()
        idle_row = QHBoxLayout(self.meta_idle)
        idle_row.setContentsMargins(2, 4, 2, 4)
        idle_row.setSpacing(12)
        idle_row.addWidget(IconTile("wand", self._theme, color_key="text_muted", tile_key="surface_alt", size=38, icon_size=18))
        idle_text = QVBoxLayout()
        idle_text.setSpacing(2)
        idle_text.addWidget(label("Link preview", "h3"))
        self.meta_idle_text = label(
            "Press “Inspect link” to fetch the title, available formats, and playlist entries with yt-dlp before downloading.",
            "muted", wrap=True,
        )
        idle_text.addWidget(self.meta_idle_text)
        idle_row.addLayout(idle_text, 1)
        meta_layout.addWidget(self.meta_idle)

        self.meta_busy = QWidget()
        busy_row = QHBoxLayout(self.meta_busy)
        busy_row.setContentsMargins(2, 4, 2, 4)
        busy_row.setSpacing(12)
        busy_row.addWidget(IconTile("refresh", self._theme, color_key="accent", tile_key="accent_soft", size=38, icon_size=18))
        busy_text = QVBoxLayout()
        busy_text.setSpacing(2)
        busy_text.addWidget(label("Inspecting link…", "h3"))
        busy_text.addWidget(label("Running yt-dlp metadata extraction. This does not download any media.", "muted", wrap=True))
        busy_row.addLayout(busy_text, 1)
        meta_layout.addWidget(self.meta_busy)

        self.meta_error = QFrame()
        self.meta_error.setProperty("role", "banner")
        self.meta_error.setProperty("tone", "danger")
        err_layout = QHBoxLayout(self.meta_error)
        err_layout.setContentsMargins(12, 10, 12, 10)
        err_layout.setSpacing(10)
        self.meta_error_icon = IconTile("alert_circle", self._theme, color_key="danger", tile_key="danger_soft", size=34, icon_size=17)
        err_layout.addWidget(self.meta_error_icon, 0, Qt.AlignmentFlag.AlignTop)
        err_text = QVBoxLayout()
        err_text.setSpacing(2)
        self.meta_error_title = label("Could not inspect link", "h3", wrap=True)
        self.meta_error_message = label("", "muted", wrap=True)
        err_text.addWidget(self.meta_error_title)
        err_text.addWidget(self.meta_error_message)
        err_layout.addLayout(err_text, 1)
        meta_layout.addWidget(self.meta_error)

        self.meta_content = QWidget()
        content_layout = QVBoxLayout(self.meta_content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(14)
        self.meta_thumb = ThumbnailWidget(self._app.thumbnails, self._theme, 188, 106, radius=12)
        top.addWidget(self.meta_thumb, 0, Qt.AlignmentFlag.AlignTop)
        info_col = QVBoxLayout()
        info_col.setSpacing(5)
        self.meta_title = label("", "h2", wrap=True)
        self.meta_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info_col.addWidget(self.meta_title)
        self.meta_badges = QHBoxLayout()
        self.meta_badges.setSpacing(6)
        info_col.addLayout(self.meta_badges)
        self.meta_subline = label("", "muted", wrap=True)
        info_col.addWidget(self.meta_subline)
        self.meta_stats = label("", "faint", wrap=True)
        info_col.addWidget(self.meta_stats)
        info_col.addStretch(1)
        top.addLayout(info_col, 1)
        content_layout.addLayout(top)

        self.meta_tabs = QTabWidget()
        self.meta_tabs.setDocumentMode(True)
        content_layout.addWidget(self.meta_tabs)

        # Formats tab
        formats_tab = QWidget()
        f_layout = QVBoxLayout(formats_tab)
        f_layout.setContentsMargins(0, 8, 0, 0)
        f_layout.setSpacing(8)
        self.formats_table = QTableWidget(0, 8)
        self.formats_table.setHorizontalHeaderLabels(["Format ID", "Ext", "Resolution", "FPS", "Video codec", "Audio codec", "Size", "Details"])
        self.formats_table.verticalHeader().setVisible(False)
        self.formats_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.formats_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.formats_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.formats_table.setShowGrid(False)
        self.formats_table.setMinimumHeight(210)
        self.formats_table.verticalHeader().setDefaultSectionSize(34)
        header = self.formats_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        f_layout.addWidget(self.formats_table)
        f_row = QHBoxLayout()
        f_row.setSpacing(8)
        self.use_format_button = IconButton("Use selected format", "check", self._theme, color_key="on_accent", variant="primary")
        self.use_format_button.setEnabled(False)
        self.use_format_button.clicked.connect(self._use_selected_format)
        f_hint = label("Selecting a row switches to Custom format and fills the selector with that exact format.", "faint", wrap=True)
        f_row.addWidget(self.use_format_button)
        f_row.addWidget(f_hint, 1)
        f_layout.addLayout(f_row)
        self.meta_tabs.addTab(formats_tab, "Formats")

        # Playlist tab
        playlist_tab = QWidget()
        p_layout = QVBoxLayout(playlist_tab)
        p_layout.setContentsMargins(0, 8, 0, 0)
        p_layout.setSpacing(8)
        self.entries_table = QTableWidget(0, 5)
        self.entries_table.setHorizontalHeaderLabels(["#", "Title", "Duration", "Uploader", "URL"])
        self.entries_table.verticalHeader().setVisible(False)
        self.entries_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.entries_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.entries_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.entries_table.setShowGrid(False)
        self.entries_table.setMinimumHeight(180)
        self.entries_table.verticalHeader().setDefaultSectionSize(34)
        e_header = self.entries_table.horizontalHeader()
        e_header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        e_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        e_header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        p_layout.addWidget(self.entries_table)
        self.entries_empty_label = label("", "faint", wrap=True)
        p_layout.addWidget(self.entries_empty_label)
        e_row = QHBoxLayout()
        e_row.setSpacing(8)
        self.use_entry_button = IconButton("Use selected entry link", "link", self._theme, color_key="accent", variant="secondary")
        self.use_entry_button.clicked.connect(self._use_selected_entry)
        self.load_entries_button = IconButton("Load all entries as links", "list", self._theme, color_key="text", variant="ghost")
        self.load_entries_button.clicked.connect(self._load_all_entries)
        e_row.addWidget(self.use_entry_button)
        e_row.addWidget(self.load_entries_button)
        e_row.addStretch(1)
        p_layout.addLayout(e_row)
        self.meta_tabs.addTab(playlist_tab, "Playlist")

        # Details tab
        details_tab = QWidget()
        d_layout = QVBoxLayout(details_tab)
        d_layout.setContentsMargins(2, 10, 2, 2)
        d_layout.setSpacing(10)
        self.details_grid = QGridLayout()
        self.details_grid.setHorizontalSpacing(16)
        self.details_grid.setVerticalSpacing(6)
        d_layout.addLayout(self.details_grid)
        d_layout.addWidget(label("Description", "section"))
        self.meta_description = label("", "muted", wrap=True)
        self.meta_description.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.meta_description.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.meta_description.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        d_layout.addWidget(self.meta_description, 1)
        self.meta_tabs.addTab(details_tab, "Details")

        meta_layout.addWidget(self.meta_content)
        layout.addWidget(self.meta_panel)
        self._set_meta_state("idle")
        return frame

    # ---------------------------------------------------------------- format card
    def _build_format_row(self) -> QWidget:
        row_widget = QWidget()
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)

        format_card = card()
        fl = QVBoxLayout(format_card)
        fl.setContentsMargins(18, 16, 18, 16)
        fl.setSpacing(11)
        fl.addWidget(label("Format & quality", "h2"))
        fl.addWidget(label("Choose a preset or switch to Custom to enter any yt-dlp format selector. Separate video and audio streams are merged with FFmpeg.", "muted", wrap=True))

        self.preset_group = QButtonGroup(self)
        self.preset_group.setExclusive(True)
        self.preset_buttons: dict[str, QPushButton] = {}
        preset_row = QHBoxLayout()
        preset_row.setSpacing(5)
        for key, text in _PRESETS:
            button = QPushButton(text)
            button.setProperty("variant", "seg")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, k=key: self._on_preset_clicked(k))
            self.preset_group.addButton(button)
            self.preset_buttons[key] = button
            preset_row.addWidget(button)
        preset_row.addStretch(1)
        fl.addLayout(preset_row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(1, 1)
        self.custom_selector = QLineEdit()
        self.custom_selector.setProperty("mono", "true")
        self.custom_selector.setPlaceholderText("bestvideo[height<=?1440]+bestaudio/best")
        grid.addWidget(label("Custom selector", "field_label"), 0, 0)
        grid.addWidget(self.custom_selector, 0, 1)

        self.format_sort = QLineEdit()
        self.format_sort.setProperty("mono", "true")
        self.format_sort.setPlaceholderText("res:1080,fps,br — optional yt-dlp -S sort fields")
        grid.addWidget(label("Format sort (-S)", "field_label"), 1, 0)
        grid.addWidget(self.format_sort, 1, 1)

        self.merge_combo = self._combo([("", "Any (let yt-dlp decide)")] + [(c, c) for c in SUPPORTED_CONTAINERS])
        grid.addWidget(label("Merge container", "field_label"), 2, 0)
        grid.addWidget(self.merge_combo, 2, 1)
        fl.addLayout(grid)

        codec_row = QHBoxLayout()
        codec_row.setSpacing(10)
        self.video_codec_combo = self._combo([("", "Any"), ("h264", "H.264 / AVC"), ("vp9", "VP9"), ("av1", "AV1"), ("h265", "H.265 / HEVC")])
        self.audio_codec_combo = self._combo([("", "Any"), ("aac", "AAC"), ("mp3", "MP3"), ("opus", "Opus"), ("vorbis", "Vorbis")])
        for title, combo in (("Preferred video codec", self.video_codec_combo), ("Preferred audio codec", self.audio_codec_combo)):
            holder = QVBoxLayout()
            holder.setSpacing(4)
            holder.addWidget(label(title, "field_label"))
            holder.addWidget(combo)
            codec_row.addLayout(holder, 1)
        fl.addLayout(codec_row)
        codec_hint = label("Codec preferences apply to presets that select video, and fall back to the best available stream when unavailable. For exact control, use Custom, format sort, or Advanced Options → Format Selection.", "faint", wrap=True)
        fl.addWidget(codec_hint)

        # Output card
        output_card = card()
        ol = QVBoxLayout(output_card)
        ol.setContentsMargins(18, 16, 18, 16)
        ol.setSpacing(11)
        ol.addWidget(label("Output & naming", "h2"))
        ogrid = QGridLayout()
        ogrid.setHorizontalSpacing(12)
        ogrid.setVerticalSpacing(9)
        ogrid.setColumnStretch(1, 1)
        self.output_dir = QLineEdit()
        self.output_dir.setPlaceholderText("Leave empty to use the folder from Settings")
        browse_btn = IconButton("Browse", "folder", self._theme, color_key="text", variant="secondary")
        browse_btn.clicked.connect(self._browse_output_dir)
        dir_row = QHBoxLayout()
        dir_row.setSpacing(6)
        dir_row.addWidget(self.output_dir, 1)
        dir_row.addWidget(browse_btn)
        ogrid.addWidget(label("Save to folder", "field_label"), 0, 0)
        ogrid.addLayout(dir_row, 0, 1)
        self.output_template = QLineEdit()
        self.output_template.setProperty("mono", "true")
        self.output_template.setPlaceholderText("%(title)s [%(id)s].%(ext)s")
        ogrid.addWidget(label("Filename template", "field_label"), 1, 0)
        ogrid.addWidget(self.output_template, 1, 1)
        ol.addLayout(ogrid)
        ol.addWidget(label("Template fields: " + _FORMAT_TOKEN_HINT, "code_hint", wrap=True))
        ol.addWidget(label("Leave a field empty to fall back to the configured default. Use Advanced Options for global post-processing and naming flags.", "faint", wrap=True))
        ol.addStretch(1)

        row.addWidget(format_card, 3)
        row.addWidget(output_card, 2)
        return row_widget

    # ----------------------------------------------------------------- audio row
    def _build_audio_row(self) -> QWidget:
        row_widget = QWidget()
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)

        audio_card = card()
        al = QVBoxLayout(audio_card)
        al.setContentsMargins(18, 16, 18, 16)
        al.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(IconTile("music", self._theme, color_key="purple", tile_key="purple_soft", size=32, icon_size=16))
        head.addWidget(label("Audio & post-processing", "h2"), 1)
        al.addLayout(head)
        self.audio_only_check = QCheckBox("Extract audio only (skip video)")
        al.addWidget(self.audio_only_check)
        agrid = QGridLayout()
        agrid.setHorizontalSpacing(12)
        agrid.setVerticalSpacing(9)
        agrid.setColumnStretch(1, 1)
        self.audio_format = self._combo([(fmt, fmt.upper() if fmt != "best" else "Best available (no conversion)") for fmt in SUPPORTED_AUDIO_FORMATS])
        self.audio_format.setCurrentIndex(self.audio_format.findData(self._app.settings.get_str("download.audio_format", "mp3")) if self.audio_format.findData(self._app.settings.get_str("download.audio_format", "mp3")) >= 0 else 0)
        self.audio_quality = self._combo([(value, text) for value, text in _AUDIO_QUALITY_CHOICES])
        quality_default = self._app.settings.get_str("download.audio_quality", "0")
        self.audio_quality.setCurrentIndex(max(0, self.audio_quality.findData(quality_default)))
        agrid.addWidget(label("Audio format", "field_label"), 0, 0)
        agrid.addWidget(self.audio_format, 0, 1)
        agrid.addWidget(label("Audio quality", "field_label"), 1, 0)
        agrid.addWidget(self.audio_quality, 1, 1)
        al.addLayout(agrid)
        self.audio_hint = label("", "faint", wrap=True)
        al.addWidget(self.audio_hint)
        self.embed_thumbnail_check = QCheckBox("Embed thumbnail / cover art")
        self.embed_thumbnail_check.setToolTip("Embed the cover art into the downloaded media file. Audio cover embedding needs a compatible format such as MP3, M4A, Opus or FLAC.")
        al.addWidget(self.embed_thumbnail_check)
        al.addStretch(1)

        subs_card = card()
        sl = QVBoxLayout(subs_card)
        sl.setContentsMargins(18, 16, 18, 16)
        sl.setSpacing(10)
        shead = QHBoxLayout()
        shead.addWidget(IconTile("file_text", self._theme, color_key="cyan", tile_key="cyan_soft", size=32, icon_size=16))
        shead.addWidget(label("Subtitles", "h2"), 1)
        sl.addLayout(shead)
        self.write_subs_check = QCheckBox("Write subtitle files")
        self.write_auto_subs_check = QCheckBox("Include auto-generated subtitles")
        self.all_subs_check = QCheckBox("All available languages")
        self.embed_subs_check = QCheckBox("Embed subtitles into video")
        checks_row = QGridLayout()
        checks_row.setHorizontalSpacing(16)
        checks_row.setVerticalSpacing(6)
        checks_row.addWidget(self.write_subs_check, 0, 0)
        checks_row.addWidget(self.write_auto_subs_check, 0, 1)
        checks_row.addWidget(self.all_subs_check, 1, 0)
        checks_row.addWidget(self.embed_subs_check, 1, 1)
        sl.addLayout(checks_row)
        sgrid = QGridLayout()
        sgrid.setHorizontalSpacing(12)
        sgrid.setVerticalSpacing(9)
        sgrid.setColumnStretch(1, 1)
        self.sub_langs = QLineEdit()
        self.sub_langs.setProperty("mono", "true")
        self.sub_langs.setPlaceholderText("en,es,fr or en.*,all")
        self.sub_langs.setText(self._app.settings.get_str("download.subtitle_languages", "en"))
        self.sub_format = self._combo([("", "Any (best)")] + [(fmt, fmt.upper()) for fmt in SUPPORTED_SUBTITLE_FORMATS])
        self.sub_convert = self._combo([("", "Keep original"), ("srt", "SRT"), ("vtt", "VTT"), ("ass", "ASS"), ("lrc", "LRC")])
        sgrid.addWidget(label("Languages", "field_label"), 0, 0)
        sgrid.addWidget(self.sub_langs, 0, 1)
        sgrid.addWidget(label("Preferred format", "field_label"), 1, 0)
        sgrid.addWidget(self.sub_format, 1, 1)
        sgrid.addWidget(label("Convert to", "field_label"), 2, 0)
        sgrid.addWidget(self.sub_convert, 2, 1)
        sl.addLayout(sgrid)

        row.addWidget(audio_card, 1)
        row.addWidget(subs_card, 1)
        return row_widget

    # -------------------------------------------------------------- playlist row
    def _build_playlist_row(self) -> QWidget:
        row_widget = QWidget()
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)

        playlist_card = card()
        pl = QVBoxLayout(playlist_card)
        pl.setContentsMargins(18, 16, 18, 16)
        pl.setSpacing(10)
        phead = QHBoxLayout()
        phead.addWidget(IconTile("list", self._theme, color_key="info", tile_key="info_soft", size=32, icon_size=16))
        phead.addWidget(label("Playlist & selection", "h2"), 1)
        pl.addLayout(phead)
        pgrid = QGridLayout()
        pgrid.setHorizontalSpacing(12)
        pgrid.setVerticalSpacing(9)
        pgrid.setColumnStretch(1, 1)
        self.playlist_items = QLineEdit()
        self.playlist_items.setProperty("mono", "true")
        self.playlist_items.setPlaceholderText("1-5,8,last")
        self.playlist_start = self._optional_spin(0, 100000, "Any")
        self.playlist_end = self._optional_spin(0, 100000, "Any")
        self.max_downloads = self._optional_spin(0, 100000, "No limit")
        self.playlist_match = QLineEdit()
        self.playlist_match.setProperty("mono", "true")
        self.playlist_match.setPlaceholderText("duration < 3600 & view_count >? 1000")
        self.download_archive = QLineEdit()
        self.download_archive.setPlaceholderText("Optional archive file path (records downloaded IDs)")
        pgrid.addWidget(label("Items", "field_label"), 0, 0)
        pgrid.addWidget(self.playlist_items, 0, 1, 1, 3)
        pgrid.addWidget(label("Start", "field_label"), 1, 0)
        pgrid.addWidget(self.playlist_start, 1, 1)
        pgrid.addWidget(label("End", "field_label"), 1, 2)
        pgrid.addWidget(self.playlist_end, 1, 3)
        pgrid.addWidget(label("Max downloads", "field_label"), 2, 0)
        pgrid.addWidget(self.max_downloads, 2, 1)
        pgrid.addWidget(label("Match filter", "field_label"), 3, 0)
        pgrid.addWidget(self.playlist_match, 3, 1, 1, 3)
        pgrid.addWidget(label("Download archive", "field_label"), 4, 0)
        pgrid.addWidget(self.download_archive, 4, 1, 1, 3)
        pl.addLayout(pgrid)
        prow = QHBoxLayout()
        prow.setSpacing(16)
        self.playlist_reverse = QCheckBox("Reverse order")
        self.playlist_random = QCheckBox("Shuffle order")
        self.playlist_break = QCheckBox("Stop at first archived item")
        self.playlist_ignore_errors = QCheckBox("Continue after item errors")
        for check in (self.playlist_reverse, self.playlist_random, self.playlist_break, self.playlist_ignore_errors):
            prow.addWidget(check)
        prow.addStretch(1)
        pl.addLayout(prow)
        pl.addStretch(1)

        extras_card = card()
        el = QVBoxLayout(extras_card)
        el.setContentsMargins(18, 16, 18, 16)
        el.setSpacing(9)
        ehead = QHBoxLayout()
        ehead.addWidget(IconTile("package", self._theme, color_key="warning", tile_key="warning_soft", size=32, icon_size=16))
        ehead.addWidget(label("Extra files & metadata", "h2"), 1)
        el.addLayout(ehead)
        self.embed_metadata_check = QCheckBox("Embed metadata into the media file")
        self.write_thumbnail_check = QCheckBox("Save thumbnail as a separate image")
        self.write_description_check = QCheckBox("Save description (.description)")
        self.write_info_json_check = QCheckBox("Save metadata sidecar (.info.json)")
        for check in (self.embed_metadata_check, self.write_thumbnail_check, self.write_description_check, self.write_info_json_check):
            el.addWidget(check)
        el.addWidget(label("Embedding requires FFmpeg. For subtitles, chapters, thumbnails and SponsorBlock, combine these with Advanced Options and per-task arguments below.", "faint", wrap=True))
        el.addStretch(1)

        row.addWidget(playlist_card, 3)
        row.addWidget(extras_card, 2)
        return row_widget

    # ---------------------------------------------------------------- advanced
    def _build_advanced_card(self) -> QFrame:
        frame = card()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(9)
        head = QHBoxLayout()
        head.addWidget(IconTile("terminal", self._theme, color_key="accent", tile_key="accent_soft", size=32, icon_size=16))
        head.addWidget(label("Per-task arguments", "h2"), 1)
        self.raw_cli_check = QCheckBox("Raw CLI mode")
        self.raw_cli_check.setToolTip(
            "Pass the arguments below verbatim to yt-dlp instead of generating managed options. "
            "Include the target URL in the arguments; the first link above is used only as the task label."
        )
        head.addWidget(self.raw_cli_check)
        layout.addLayout(head)
        self.extra_args = QLineEdit()
        self.extra_args.setProperty("mono", "true")
        self.extra_args.setPlaceholderText("--sponsorblock-remove sponsor --write-chapters --embed-chapters")
        layout.addWidget(self.extra_args)
        self.raw_hint = label(
            "Extra arguments are appended verbatim after structured and advanced options (before the URL), so they can override earlier flags. "
            "They are stored with the task in the local database, so credential flags are rejected here — configure authentication in Advanced Options → Authentication (session-only) or use CLI Console.",
            "faint", wrap=True,
        )
        layout.addWidget(self.raw_hint)
        return frame

    # ----------------------------------------------------------------- preview
    def _build_preview_card(self) -> QFrame:
        frame = card()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label("Command preview (credentials redacted)", "h3"), 1)
        self.copy_preview_button = IconButton("Copy", "copy", self._theme, color_key="text", variant="secondary")
        self.copy_preview_button.clicked.connect(self._copy_preview)
        head.addWidget(self.copy_preview_button)
        layout.addLayout(head)
        self.preview_label = QLabel("")
        self.preview_label.setObjectName("PreviewCode")
        self.preview_label.setWordWrap(True)
        self.preview_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.preview_label)
        self.preview_note = label("This preview is generated from the current form and settings. It is never executed through a shell.", "faint", wrap=True)
        layout.addWidget(self.preview_note)
        self._preview_text = ""
        return frame

    # -------------------------------------------------------------- action bar
    def _build_action_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("ActionBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(28, 12, 28, 12)
        layout.setSpacing(10)
        self.action_status = label("Ready.", "muted", wrap=True)
        layout.addWidget(self.action_status, 1)
        self.save_defaults_button = IconButton("Save as defaults", "save", self._theme, color_key="text_muted", variant="ghost")
        self.save_defaults_button.setToolTip("Remember this output folder, template, format preset, and audio settings as defaults for new downloads.")
        self.save_defaults_button.clicked.connect(self._save_as_defaults)
        self.reset_button = IconButton("Reset", "rotate", self._theme, color_key="text_muted", variant="ghost")
        self.reset_button.clicked.connect(self._reset_form)
        self.start_first_button = IconButton("Download first", "zap", self._theme, color_key="accent", variant="secondary")
        self.start_first_button.setToolTip("Add to the front of the queue and start as soon as a download slot is free.")
        self.start_first_button.clicked.connect(lambda: self._submit(priority=True))
        self.add_button = IconButton("Add to Queue", "plus", self._theme, color_key="on_accent", variant="primary")
        self.add_button.clicked.connect(lambda: self._submit(priority=False))
        layout.addWidget(self.save_defaults_button)
        layout.addWidget(self.reset_button)
        layout.addWidget(self.start_first_button)
        layout.addWidget(self.add_button)
        return bar

    # ------------------------------------------------------------------ helpers
    def _combo(self, items: list[tuple[str, str]]) -> QComboBox:
        combo = QComboBox()
        for value, text in items:
            combo.addItem(text, value)
        return combo

    def _optional_spin(self, minimum: int, maximum: int, zero_text: str) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(0)
        spin.setSpecialValueText(zero_text)
        spin.setMinimumWidth(90)
        return spin

    def _icon_button(self, text: str, icon_name: str, variant: str, color_key: str, slot) -> IconButton:
        button = IconButton(text, icon_name, self._theme, color_key=color_key, variant=variant)
        button.clicked.connect(slot)
        return button

    # ------------------------------------------------------------------- signals
    def _connect_signals(self) -> None:
        self.url_edit.textChanged.connect(self._on_url_changed)
        self.custom_selector.textChanged.connect(self._schedule_preview)
        self.format_sort.textChanged.connect(self._schedule_preview)
        self.merge_combo.currentIndexChanged.connect(self._schedule_preview)
        self.video_codec_combo.currentIndexChanged.connect(self._schedule_preview)
        self.audio_codec_combo.currentIndexChanged.connect(self._schedule_preview)
        self.output_dir.textChanged.connect(self._schedule_preview)
        self.output_template.textChanged.connect(self._schedule_preview)
        self.audio_format.currentIndexChanged.connect(self._on_audio_changed)
        self.audio_quality.currentIndexChanged.connect(self._on_audio_changed)
        self.audio_only_check.toggled.connect(self._on_audio_only_toggled)
        self.embed_thumbnail_check.toggled.connect(self._schedule_preview)
        self.embed_metadata_check.toggled.connect(self._schedule_preview)
        self.write_thumbnail_check.toggled.connect(self._schedule_preview)
        self.write_description_check.toggled.connect(self._schedule_preview)
        self.write_info_json_check.toggled.connect(self._schedule_preview)
        self.write_subs_check.toggled.connect(self._schedule_preview)
        self.write_auto_subs_check.toggled.connect(self._on_auto_subs_toggled)
        self.all_subs_check.toggled.connect(self._schedule_preview)
        self.embed_subs_check.toggled.connect(self._schedule_preview)
        self.sub_langs.textChanged.connect(self._schedule_preview)
        self.sub_format.currentIndexChanged.connect(self._schedule_preview)
        self.sub_convert.currentIndexChanged.connect(self._schedule_preview)
        self.playlist_items.textChanged.connect(self._schedule_preview)
        self.playlist_start.valueChanged.connect(self._schedule_preview)
        self.playlist_end.valueChanged.connect(self._schedule_preview)
        self.playlist_reverse.toggled.connect(self._schedule_preview)
        self.playlist_random.toggled.connect(self._schedule_preview)
        self.max_downloads.valueChanged.connect(self._schedule_preview)
        self.playlist_match.textChanged.connect(self._schedule_preview)
        self.playlist_break.toggled.connect(self._schedule_preview)
        self.playlist_ignore_errors.toggled.connect(self._schedule_preview)
        self.download_archive.textChanged.connect(self._schedule_preview)
        self.extra_args.textChanged.connect(self._schedule_preview)
        self.raw_cli_check.toggled.connect(self._on_raw_toggled)
        self.formats_table.itemSelectionChanged.connect(self._on_format_selection_changed)
        self.formats_table.cellDoubleClicked.connect(lambda row, col: self._use_selected_format())
        self.entries_table.itemSelectionChanged.connect(self._on_entry_selection_changed)
        self.entries_table.cellDoubleClicked.connect(lambda row, col: self._use_selected_entry())

        self._app.metadata_extractor.finished.connect(self._on_metadata_finished)
        self._app.metadata_extractor.failed.connect(self._on_metadata_failed)
        self._app.ffmpeg.changed.connect(self._refresh_ffmpeg_state)
        self._app.events.settings_changed.connect(self._on_settings_changed)
        self._app.events.engine_changed.connect(self._update_preview)

    # -------------------------------------------------------------------- preset
    def _on_preset_clicked(self, key: str) -> None:
        self._apply_preset(key)

    def _apply_preset(self, key: str) -> None:
        if key not in self.preset_buttons:
            key = "best"
        self._preset = key
        self.preset_buttons[key].setChecked(True)
        wants_audio = key == "audio"
        if self.audio_only_check.isChecked() != wants_audio:
            self.audio_only_check.blockSignals(True)
            self.audio_only_check.setChecked(wants_audio)
            self.audio_only_check.blockSignals(False)
        self.custom_selector.setEnabled(key == "custom" and not self.raw_cli_check.isChecked())
        self._apply_enabled_state()
        self._schedule_preview()

    def _on_audio_only_toggled(self, checked: bool) -> None:
        if checked:
            if self._preset != "audio":
                self._preset = "audio"
                self.preset_buttons["audio"].setChecked(True)
        else:
            if self._preset == "audio":
                self._preset = "best"
                self.preset_buttons["best"].setChecked(True)
        self._apply_enabled_state()
        self._schedule_preview()

    def _on_auto_subs_toggled(self, checked: bool) -> None:
        if checked and not self.write_subs_check.isChecked():
            self.write_subs_check.setChecked(True)
        self._schedule_preview()

    def _apply_enabled_state(self) -> None:
        raw = self.raw_cli_check.isChecked()
        audio_only = self._preset == "audio"
        structured = not raw
        for button in self.preset_buttons.values():
            button.setEnabled(structured)
        self.custom_selector.setEnabled(structured and self._preset == "custom")
        self.audio_only_check.setEnabled(structured)
        self.audio_format.setEnabled(structured and audio_only)
        self.audio_quality.setEnabled(structured and audio_only)
        self.embed_thumbnail_check.setEnabled(structured)
        self.extra_args.setEnabled(True)
        self._update_audio_hint()

    def _on_raw_toggled(self, checked: bool) -> None:
        self._apply_enabled_state()
        self.raw_hint.setVisible(True)
        if checked:
            self.action_status.setText("Raw CLI mode: the arguments below are passed verbatim. Include the URL; the first link above labels the task.")
        else:
            self.action_status.setText("Ready.")
        self._schedule_preview()

    # ----------------------------------------------------------------------- URLs
    def _on_settings_changed(self, key: str) -> None:
        if key == "download.audio_format":
            idx = self.audio_format.findData(self._app.settings.get_str(key))
            if idx >= 0 and not self.isVisible():
                self.audio_format.setCurrentIndex(idx)
        self._refresh_ffmpeg_state()

    def _on_url_changed(self) -> None:
        self._update_url_state()
        text = self.url_edit.toPlainText()
        if self._inspect_request_id is None and (self._metadata is not None or self.meta_error.isVisible()):
            # Clear a stale preview (or error) as soon as the inspected link
            # is replaced or removed.
            shown_url = self._metadata_url or self._inspection_url
            valid, _ = split_urls(text)
            if not valid or (shown_url and valid[0] != shown_url):
                self._clear_metadata()
        if self._inspect_request_id is not None:
            valid, _ = split_urls(text)
            if not valid or valid[0] != self._inspection_url:
                self._app.metadata_extractor.cancel(self._inspect_request_id)
                self._inspect_request_id = None
                self._set_busy(False)
                self._set_meta_state("idle")
                self.meta_idle_text.setText("The link changed while inspecting. Press “Inspect link” to fetch details for the new link.")
        self._schedule_preview()

    @property
    def _metadata_error_active(self) -> bool:
        return self.meta_error.isVisible() and self.meta_content.isHidden()

    def _update_url_state(self) -> None:
        text = self.url_edit.toPlainText()
        self._valid_urls, self._invalid_urls = split_urls(text)
        count = len(self._valid_urls)
        invalid = len(self._invalid_urls)
        if count == 0 and invalid == 0:
            self.url_status.setText("Paste one or more links to begin.")
            self.inspect_button.setEnabled(False)
        elif count == 0:
            self.url_status.setText(f"No valid links found ({invalid} unrecognised token{'s' if invalid != 1 else ''}). URLs must start with http:// or https://.")
            self.inspect_button.setEnabled(False)
        else:
            parts = [f"{count} valid link{'s' if count != 1 else ''} ready"]
            if invalid:
                parts.append(f"{invalid} unrecognised token{'s' if invalid != 1 else ''} will be skipped")
            self.url_status.setText(" · ".join(parts))
            self.inspect_button.setEnabled(count == 1 and self._inspect_request_id is None)
        if count > 1:
            self.inspect_button.setToolTip("Inspect link works with one URL at a time.")
        elif count == 1:
            self.inspect_button.setToolTip("Fetch metadata and formats for this link without downloading.")
        if count == 0 and self._invalid_urls:
            self.url_status.setStyleSheet(f"color: {self._theme.color('warning')};")
        else:
            self.url_status.setStyleSheet("")

    def _paste_url(self) -> None:
        from PySide6.QtGui import QGuiApplication

        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            text = clipboard.text().strip()
            if text:
                self.url_edit.setPlainText(text)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.inspect_button.setEnabled((not busy) and len(self._valid_urls) == 1 and self._inspect_request_id is None)
        self.inspect_button.setText("Inspecting…" if busy else "Inspect link")
        self.add_button.setEnabled(not busy)
        self.start_first_button.setEnabled(not busy)

    # --------------------------------------------------------------- inspection
    def _inspect(self) -> None:
        if self._inspect_request_id is not None:
            return
        if len(self._valid_urls) != 1:
            self.action_status.setText("Enter exactly one valid link to inspect.")
            return
        if not self._app.ytdlp.info.available:
            self._set_meta_state("error")
            self.meta_error_title.setText("yt-dlp is not available")
            self.meta_error_message.setText(
                self._app.ytdlp.info.error or "Configure the yt-dlp executable in Settings → Dependencies, then try again."
            )
            self.meta_idle_text.setText("yt-dlp must be configured before links can be inspected.")
            return
        url = self._valid_urls[0]
        self._inspection_url = url
        self._set_meta_state("busy")
        self._set_busy(True)
        self.inspect_button.setText("Inspecting…")
        request_id = self._app.start_metadata_extraction(url)
        if request_id is None:
            self._set_busy(False)
            return
        self._inspect_request_id = request_id

    def _on_metadata_finished(self, request_id: str, metadata: object) -> None:
        if request_id != self._inspect_request_id:
            return
        self._inspect_request_id = None
        self._set_busy(False)
        if not isinstance(metadata, MediaMetadata):
            return
        self._metadata = metadata
        self._metadata_url = self._inspection_url
        self._populate_metadata(metadata)
        self._set_meta_state("content")

    def _on_metadata_failed(self, request_id: str, error: object) -> None:
        if request_id != self._inspect_request_id:
            return
        self._inspect_request_id = None
        self._set_busy(False)
        self._metadata = None
        self._metadata_url = ""
        info = error if isinstance(error, ErrorInfo) else ErrorInfo(
            code="metadata_failed", title="Could not inspect link",
            message=str(error), hint="Check the link and try again.", retryable=False, detail="",
        )
        self.meta_error_title.setText(info.title)
        self.meta_error_message.setText(f"{info.message} {info.hint}".strip())
        self._set_meta_state("error")

    def _set_meta_state(self, state: str) -> None:
        self.meta_idle.setVisible(state == "idle")
        self.meta_busy.setVisible(state == "busy")
        self.meta_error.setVisible(state == "error")
        self.meta_content.setVisible(state == "content")
        if state == "idle":
            self.meta_error_title.setText("")

    def _clear_metadata(self) -> None:
        self._metadata = None
        self._metadata_url = ""
        self._inspection_url = ""
        self.meta_thumb.clear()
        self._set_meta_state("idle")
        self.meta_idle_text.setText(
            "Press “Inspect link” to fetch the title, available formats, and playlist entries with yt-dlp before downloading."
        )

    def _clear_layout(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _populate_metadata(self, meta: MediaMetadata) -> None:
        self.meta_title.setText(meta.title or meta.webpage_url)
        self.meta_thumb.set_media(meta.thumbnail_url, "video")
        self._clear_layout(self.meta_badges)
        kind_badge = "audio" if self._is_audio_only_metadata(meta) else "video"
        self.meta_badges.addWidget(Badge("Playlist" if meta.is_playlist else "Single media", "accent"))
        self.meta_badges.addWidget(Badge(meta.platform_label, "purple" if not meta.is_playlist else "cyan"))
        if meta.live_status and meta.live_status not in {"not_live", "none", "was_live"}:
            self.meta_badges.addWidget(Badge(meta.live_status.replace("_", " ").title(), "warning"))
        if meta.age_limit:
            self.meta_badges.addWidget(Badge(f"{meta.age_limit}+", "danger"))
        self.meta_badges.addStretch(1)

        sub_parts = [meta.uploader_label]
        if meta.duration:
            sub_parts.append(format_duration(meta.duration))
        if meta.upload_date:
            sub_parts.append(meta.upload_date)
        self.meta_subline.setText("  ·  ".join(part for part in sub_parts if part and part != "—"))
        stats_parts: list[str] = []
        if meta.view_count is not None:
            stats_parts.append(f"{format_count(meta.view_count)} views")
        if meta.like_count is not None:
            stats_parts.append(f"{format_count(meta.like_count)} likes")
        stats_parts.append(f"{len(meta.formats)} formats")
        if meta.all_subtitle_languages:
            stats_parts.append(f"{len(meta.all_subtitle_languages)} subtitle languages")
        self.meta_stats.setText("  ·  ".join(stats_parts))

        # Formats table
        self.formats_table.setRowCount(0)
        for fmt in meta.formats:
            row = self.formats_table.rowCount()
            self.formats_table.insertRow(row)
            fps = f"{fmt.fps:g}" if fmt.fps else "—"
            details = fmt.format_note or fmt.note or fmt.protocol or ""
            if fmt.dynamic_range and fmt.dynamic_range.lower() not in {"sdr", "none"}:
                details = f"{details} · {fmt.dynamic_range}".strip(" ·")
            values = [
                fmt.format_id or "—", fmt.ext or "—", fmt.resolution_label, fps,
                fmt.vcodec_label, fmt.acodec_label, format_bytes(fmt.filesize) if fmt.filesize else "—", details,
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, fmt)
                self.formats_table.setItem(row, column, item)
        self.meta_tabs.setTabText(0, f"Formats ({len(meta.formats)})")
        self._on_format_selection_changed()

        # Playlist table
        self.entries_table.setRowCount(0)
        for entry in meta.entries:
            row = self.entries_table.rowCount()
            self.entries_table.insertRow(row)
            values = [str(entry.index), entry.title, format_duration(entry.duration) if entry.duration else "—", entry.uploader or "—", entry.url or "—"]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, entry)
                self.entries_table.setItem(row, column, item)
        count = len(meta.entries)
        self.meta_tabs.setTabText(1, f"Playlist ({count})" if meta.is_playlist else "Playlist")
        if count:
            self.entries_empty_label.setText(f"{count} playlist entr{'y' if count == 1 else 'ies'} listed. Use an entry's direct link to download it on its own.")
        else:
            self.entries_empty_label.setText("This link resolves to a single media item — no playlist entries.")
        self.use_entry_button.setEnabled(False)
        self.load_entries_button.setEnabled(bool(meta.entries))

        # Details tab
        self._clear_layout(self.details_grid)
        detail_rows = [
            ("Webpage", meta.webpage_url),
            ("Extractor", meta.platform_label),
            ("Uploader / channel", meta.uploader_label),
            ("Duration", format_duration(meta.duration) if meta.duration else "—"),
            ("Upload date", meta.upload_date or "—"),
            ("Views", format_count(meta.view_count) if meta.view_count is not None else "—"),
            ("Likes", format_count(meta.like_count) if meta.like_count is not None else "—"),
            ("Availability", meta.availability or "—"),
            ("Subtitles", f"{len(meta.subtitle_languages)} manual · {len(meta.automatic_caption_languages)} automatic" if meta.all_subtitle_languages else "None reported"),
        ]
        for row_index, (name, value) in enumerate(detail_rows):
            self.details_grid.addWidget(label(name, "field_label"), row_index, 0)
            value_label = label(value or "—", "muted", wrap=True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.details_grid.addWidget(value_label, row_index, 1)
        self.details_grid.setColumnStretch(1, 1)
        self.meta_description.setText(meta.description.strip() or "No description provided by the extractor.")

    @staticmethod
    def _is_audio_only_metadata(meta: MediaMetadata) -> bool:
        return bool(meta.formats) and all(not f.has_video for f in meta.formats)

    # ----------------------------------------------------------- metadata actions
    def _on_format_selection_changed(self) -> None:
        has_selection = bool(self.formats_table.selectionModel() and self.formats_table.selectionModel().selectedRows())
        self.use_format_button.setEnabled(has_selection)

    def _use_selected_format(self) -> None:
        row = self.formats_table.currentRow()
        if row < 0:
            return
        item = self.formats_table.item(row, 0)
        if item is None:
            return
        fmt = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(fmt, FormatInfo):
            return
        selector = format_selector_for_format_id({
            "format_id": fmt.format_id, "vcodec": fmt.vcodec, "acodec": fmt.acodec,
        })
        self.custom_selector.setText(selector)
        self.preset_buttons["custom"].setChecked(True)
        self._preset = "custom"
        self._apply_preset("custom")
        self.custom_selector.setText(selector)
        # Audio-only formats with an audio-only selection should also flip the
        # audio-only switch so conversion options become available.
        if not fmt.has_video and fmt.has_audio:
            self.audio_only_check.blockSignals(True)
            self.audio_only_check.setChecked(True)
            self.audio_only_check.blockSignals(False)
            self._apply_enabled_state()
        self.action_status.setText(f"Using format {fmt.format_id} ({fmt.resolution_label}, {fmt.ext or 'auto'}) in the custom selector.")

    def _on_entry_selection_changed(self) -> None:
        has_selection = bool(self.entries_table.selectionModel() and self.entries_table.selectionModel().selectedRows())
        self.use_entry_button.setEnabled(has_selection)

    def _use_selected_entry(self) -> None:
        row = self.entries_table.currentRow()
        if row < 0:
            return
        item = self.entries_table.item(row, 0)
        if item is None:
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        url = getattr(entry, "url", "")
        if not url:
            self.action_status.setText("This entry has no direct URL; inspect the playlist URL directly or use playlist items.")
            return
        self.url_edit.setPlainText(url)
        self.action_status.setText("Loaded the selected playlist entry as a link.")

    def _load_all_entries(self) -> None:
        if self._metadata is None:
            return
        urls = [entry.url for entry in self._metadata.entries if entry.url]
        if not urls:
            self.action_status.setText("No direct entry URLs were reported. Use Playlist items (e.g. 1-5) instead.")
            return
        self.url_edit.setPlainText("\n".join(urls))
        self.action_status.setText(f"Loaded {len(urls)} playlist entries into the link box.")

    # --------------------------------------------------------------------- audio
    def _refresh_ffmpeg_state(self) -> None:
        self._update_audio_hint()
        self._schedule_preview()

    def _on_theme_changed(self, _name: str) -> None:
        self._update_audio_hint()
        self._update_url_state()

    def _update_audio_hint(self) -> None:
        fmt = str(self.audio_format.currentData() or "mp3")
        ffmpeg = self._app.ffmpeg.info
        warning = False
        if not ffmpeg.available:
            text = "FFmpeg is not detected. Audio extraction, merging, embedding and SponsorBlock removal need FFmpeg — configure it in Settings → Dependencies."
            warning = True
        elif fmt not in {"", "best"} and not ffmpeg.supports_audio_format(fmt):
            available = ", ".join(sorted(fmt_name for fmt_name in SUPPORTED_AUDIO_FORMATS if fmt_name != "best" and ffmpeg.supports_audio_format(fmt_name)))
            text = f"This FFmpeg build has no encoder for {fmt.upper()}. Supported here: {available or 'none detected'}."
            warning = True
        elif fmt == "best":
            text = "Audio is kept in its original format — no conversion is performed."
        else:
            text = f"Audio will be converted to {fmt.upper()} with FFmpeg at quality {self.audio_quality.currentData()}."
            if fmt not in {"mp3", "m4a", "opus", "flac"} and self.embed_thumbnail_check.isChecked():
                text += " Cover embedding may not be supported for this format."
        self.audio_hint.setText(text)
        self.audio_hint.setStyleSheet(f"color: {self._theme.color('warning' if warning else 'text_faint')};" if warning else "")

    def _on_audio_changed(self) -> None:
        self._update_audio_hint()
        self._schedule_preview()

    # ------------------------------------------------------------------ collect
    def _current_selector(self) -> str:
        video_codec = str(self.video_codec_combo.currentData() or "")
        audio_codec = str(self.audio_codec_combo.currentData() or "")
        if self._preset == "custom":
            return FormatPreferences(mode="custom", custom_selector=self.custom_selector.text()).build_selector()
        if self._preset == "best":
            return FormatPreferences(mode="best", video_codec=video_codec, audio_codec=audio_codec).build_selector()
        if self._preset in {"1080", "720"}:
            return FormatPreferences(
                mode="resolution", resolution=1080 if self._preset == "1080" else 720,
                video_codec=video_codec, audio_codec=audio_codec,
            ).build_selector()
        # audio
        return "bestaudio/best"

    def _collect_options(self) -> DownloadOptions:
        raw_tokens = tuple(parse_argument_string(self.extra_args.text())) if self.extra_args.text().strip() else ()
        audio_only = self._preset == "audio"
        return DownloadOptions(
            output_dir=self.output_dir.text().strip(),
            output_template=self.output_template.text().strip(),
            format_selector=self._current_selector(),
            format_sort=self.format_sort.text().strip(),
            merge_output_format=str(self.merge_combo.currentData() or "") if not audio_only else "",
            audio_only=audio_only,
            audio_format=str(self.audio_format.currentData() or "mp3") if audio_only else "mp3",
            audio_quality=str(self.audio_quality.currentData() or "0"),
            embed_thumbnail=self.embed_thumbnail_check.isChecked(),
            embed_metadata=self.embed_metadata_check.isChecked(),
            write_thumbnail=self.write_thumbnail_check.isChecked(),
            write_description=self.write_description_check.isChecked(),
            write_info_json=self.write_info_json_check.isChecked(),
            subtitles=SubtitleOptions(
                write_subs=self.write_subs_check.isChecked(),
                write_auto_subs=self.write_auto_subs_check.isChecked(),
                languages=self.sub_langs.text().strip() or "en",
                all_languages=self.all_subs_check.isChecked(),
                embed=self.embed_subs_check.isChecked(),
                sub_format=str(self.sub_format.currentData() or ""),
                convert_format=str(self.sub_convert.currentData() or ""),
            ),
            playlist=PlaylistOptions(
                items=self.playlist_items.text().strip(),
                start=int(self.playlist_start.value()) or None,
                end=int(self.playlist_end.value()) or None,
                reverse=self.playlist_reverse.isChecked(),
                random=self.playlist_random.isChecked(),
                max_downloads=int(self.max_downloads.value()) or None,
                match_filter=self.playlist_match.text().strip(),
                break_on_existing=self.playlist_break.isChecked(),
                ignore_errors=self.playlist_ignore_errors.isChecked(),
                download_archive=self.download_archive.text().strip(),
            ),
            extra_args=raw_tokens,
            raw_cli=self.raw_cli_check.isChecked(),
        )

    # ------------------------------------------------------------------- preview
    def _schedule_preview(self, *_args) -> None:
        self._preview_timer.start()

    def _update_preview(self) -> None:
        if not hasattr(self, "preview_label"):
            return
        try:
            options = self._collect_options()
        except ValidationError as exc:
            self._preview_text = f"Invalid arguments: {exc.message}"
            self.preview_label.setText(self._preview_text)
            self.preview_note.setText("Fix the per-task arguments to see a valid command preview.")
            return
        except Exception as exc:  # pragma: no cover - defensive
            self._preview_text = f"Preview unavailable: {exc}"
            self.preview_label.setText(self._preview_text)
            return
        url = self._valid_urls[0] if self._valid_urls else "URL"
        try:
            command = self._app.downloads.preview_command(url, options)
            self._preview_text = command.display()
            self.preview_label.setText(self._preview_text)
            if options.raw_cli:
                self.preview_note.setText("Raw CLI mode: these arguments are passed verbatim with no managed options, URL, progress templates, or history file tracking. The first link labels the task.")
            else:
                self.preview_note.setText("Generated from the current form and settings. Secrets are shown as <redacted>; the command is never run through a shell.")
        except YtdlStudioError as exc:
            self._preview_text = f"Configuration problem: {exc.message}"
            self.preview_label.setText(self._preview_text)
            self.preview_note.setText("Fix the highlighted configuration in Advanced Options or Settings, then return here.")
        except Exception as exc:  # pragma: no cover - defensive
            self._preview_text = f"Preview unavailable: {exc}"
            self.preview_label.setText(self._preview_text)

    def _copy_preview(self) -> None:
        if not self._preview_text:
            return
        copy_to_clipboard(self._preview_text)
        self.action_status.setText("Copied the command preview to the clipboard.")

    # ------------------------------------------------------------------ browsing
    def _browse_output_dir(self) -> None:
        current = self.output_dir.text().strip() or self._app.settings.get_str("download.directory")
        chosen = QFileDialog.getExistingDirectory(self, "Choose output folder", current)
        if chosen:
            self.output_dir.setText(chosen)

    # -------------------------------------------------------------------- submit
    def _validate_for_submit(self, options: DownloadOptions) -> str | None:
        if options.audio_only:
            ffmpeg = self._app.ffmpeg.info
            if not ffmpeg.available:
                return "Extracting audio needs FFmpeg, which was not detected. Install FFmpeg or configure it in Settings → Dependencies."
            fmt = options.audio_format
            if fmt not in {"", "best"} and not ffmpeg.supports_audio_format(fmt):
                return f"The installed FFmpeg build has no encoder for {fmt.upper()}. Choose another audio format or install a full FFmpeg build."
            if self.embed_thumbnail_check.isChecked() and not supports_embedded_thumbnail(fmt):
                return f"Embedding cover art is not supported for {fmt.upper()} output. Choose MP3, M4A, Opus, or FLAC, or disable thumbnail embedding."
        if self.embed_thumbnail_check.isChecked() or self.embed_metadata_check.isChecked() or self.embed_subs_check.isChecked():
            if not self._app.ffmpeg.info.available and not options.raw_cli:
                return "Thumbnail/metadata/subtitle embedding needs FFmpeg, which was not detected. Install FFmpeg or disable embedding."
        if not self._app.ytdlp.info.available and not options.raw_cli:
            # A task could still be queued while detection is running; only
            # block once detection has completed and found nothing usable.
            if not self._app.ytdlp.is_probing:
                return "yt-dlp is not available. Configure its path in Settings → Dependencies before adding downloads."
        for token in options.extra_args:
            if is_sensitive_argument_token(token):
                return (
                    "Credential-bearing options cannot be stored with a download task "
                    f"({token.split('=', 1)[0]}). Configure authentication in Advanced Options → Authentication "
                    "(session-only) or run the command in CLI Console."
                )
        return None

    def _submit(self, *, priority: bool) -> None:
        if self._busy:
            return
        try:
            options = self._collect_options()
        except ValidationError as exc:
            self.action_status.setText(f"Invalid options: {exc.message}")
            return
        if not self._valid_urls:
            self.action_status.setText("Enter at least one valid link before adding to the queue.")
            self.url_edit.setFocus()
            return
        problem = self._validate_for_submit(options)
        if problem:
            self.action_status.setText(problem)
            self._app.events.notification.emit("warning", "Cannot add download", problem)
            return
        if options.raw_cli and len(self._valid_urls) > 1:
            self.action_status.setText("Raw CLI mode supports one task at a time. Include the target URL in the arguments and keep one link above as the task label.")
            return
        urls = self._valid_urls
        metadata_map = {}
        seeds = {}
        if self._metadata is not None and self._metadata_url and len(urls) == 1 and urls[0] == self._metadata_url:
            metadata_map[urls[0]] = self._metadata
        try:
            created = self._app.downloads.enqueue(urls, options, priority=priority, metadata=metadata_map, seeds=seeds)
        except YtdlStudioError as exc:
            self.action_status.setText(exc.message)
            self._app.events.notification.emit("warning", "Could not add download", exc.message)
            return
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Unexpected error while adding downloads")
            self.action_status.setText("An unexpected error occurred while adding the download.")
            self._app.events.notification.emit("error", "Could not add download", str(exc))
            return
        if not created:
            self.action_status.setText("No new downloads were added — the links are already queued or downloading.")
            return
        self._reset_links_and_metadata()
        verb = "Added to the front of the queue" if priority else "Added to the queue"
        self.action_status.setText(f"{verb}: {len(created)} download{'s' if len(created) != 1 else ''}.")
        self.navigate_requested.emit("active" if priority else "queue")

    def _reset_links_and_metadata(self) -> None:
        self.url_edit.clear()
        self._clear_metadata()
        self._update_url_state()
        self._update_preview()

    # --------------------------------------------------------------------- reset
    def _reset_form(self) -> None:
        if self._inspect_request_id is not None:
            self._app.metadata_extractor.cancel(self._inspect_request_id)
            self._inspect_request_id = None
            self._set_busy(False)
        self.url_edit.clear()
        self._clear_metadata()
        self.custom_selector.clear()
        self.format_sort.clear()
        self.merge_combo.setCurrentIndex(0)
        self.video_codec_combo.setCurrentIndex(0)
        self.audio_codec_combo.setCurrentIndex(0)
        self.output_dir.clear()
        self.output_template.clear()
        self.audio_format.setCurrentIndex(max(0, self.audio_format.findData("mp3")))
        self.audio_quality.setCurrentIndex(0)
        for check in (
            self.audio_only_check, self.embed_thumbnail_check, self.embed_metadata_check,
            self.write_thumbnail_check, self.write_description_check, self.write_info_json_check,
            self.write_subs_check, self.write_auto_subs_check, self.all_subs_check, self.embed_subs_check,
            self.playlist_reverse, self.playlist_random, self.playlist_break, self.playlist_ignore_errors,
            self.raw_cli_check,
        ):
            check.setChecked(False)
        self.sub_langs.setText("en")
        self.sub_format.setCurrentIndex(0)
        self.sub_convert.setCurrentIndex(0)
        self.playlist_items.clear()
        self.playlist_start.setValue(0)
        self.playlist_end.setValue(0)
        self.max_downloads.setValue(0)
        self.playlist_match.clear()
        self.download_archive.clear()
        self.extra_args.clear()
        self._apply_preset("best")
        self.action_status.setText("Form reset.")
        self._update_preview()

    # ------------------------------------------------------------------ defaults
    def _save_as_defaults(self) -> None:
        try:
            options = self._collect_options()
        except ValidationError as exc:
            self.action_status.setText(f"Cannot save defaults: {exc.message}")
            return
        updates: dict[str, object] = {
            "download.output_template": options.output_template,
            "download.audio_format": str(self.audio_format.currentData() or "mp3"),
            "download.audio_quality": str(self.audio_quality.currentData() or "0"),
            "download.subtitle_languages": options.subtitles.languages or "en",
        }
        if options.output_dir:
            updates["download.directory"] = options.output_dir
        if not options.raw_cli and self._preset != "audio":
            updates["download.default_format"] = options.format_selector
        try:
            self._app.settings.set_many(updates)
        except ValidationError as exc:
            self.action_status.setText(f"Could not save defaults: {exc.message}")
            return
        self.action_status.setText("Saved the output folder, template, format preset, and audio settings as defaults.")

    # --------------------------------------------------------------------- theme
    def on_show(self) -> None:
        self._update_preview()
        self._update_url_state()
        self._update_audio_hint()
