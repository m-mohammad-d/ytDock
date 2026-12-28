"""New Download page: link inspection, structured options, and command preview."""

from __future__ import annotations

import logging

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
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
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
    AUDIO_CODEC_CHOICES,
    AUDIO_QUALITY_CHOICES,
    CONTAINER_CHOICES,
    FRAME_RATE_CHOICES,
    VIDEO_CODEC_CHOICES,
    FormatCatalog,
    FormatChoice,
    FormatPreferences,
    audio_quality_label,
    build_format_catalog,
    build_format_detail,
    exact_format_selector,
    normalize_audio_codec,
    normalize_audio_quality,
    normalize_frame_rate,
    normalize_resolution,
    normalize_video_codec,
    resolution_label,
    supports_embedded_thumbnail,
)
from ytdl_studio.downloads.models import (
    DownloadOptions,
    PlaylistOptions,
    SubtitleOptions,
)
from ytdl_studio.downloads.playlist_selection import validate_playlist_options
from ytdl_studio.downloads.subtitles import (
    CONVERTIBLE_SUBTITLE_FORMATS,
    normalize_language_list,
    subtitle_format_choices,
    validate_subtitle_options,
    validate_subtitle_selection_against_tracks,
)
from ytdl_studio.engine.error_classifier import ErrorInfo
from ytdl_studio.engine.metadata_extractor import FormatInfo, MediaMetadata
from ytdl_studio.ui.components.common import (
    Badge,
    CollapsibleSection,
    IconButton,
    IconTile,
    PageHeader,
    ThumbnailWidget,
    card,
    label,
)
from ytdl_studio.ui.desktop import copy_to_clipboard
from ytdl_studio.ui.theme import ThemeManager
from ytdl_studio.utils.formatting import (
    format_bytes,
    format_count,
    format_duration,
)
from ytdl_studio.utils.redaction import is_sensitive_argument_token
from ytdl_studio.utils.validation import parse_argument_string, split_urls

logger = logging.getLogger(__name__)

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
        self._last_inspection_error: ErrorInfo | None = None
        self._valid_urls: list[str] = []
        self._invalid_urls: list[str] = []
        self._preset = "best"
        self._quality_key = "best"
        self._preferred_quality_key = "best"
        self._quality_user_selected = False
        self._quality_fallback_message = ""
        self._catalog = FormatCatalog()
        self._resolution: int | None = None
        self._resolution_buttons: dict[int | None, QPushButton] = {}
        self._quality_buttons: dict[str, QPushButton] = {}
        self._busy = False
        self._playlist_entries: list = []
        self._playlist_checked: set[int] = set()
        self._playlist_user_cleared = False
        self._syncing_playlist = False
        self._syncing_sub_langs = False
        self._syncing_sub_list = False
        self._inspect_timer = QTimer(self)
        self._inspect_timer.setSingleShot(True)
        self._inspect_timer.setInterval(550)
        self._inspect_timer.timeout.connect(self._auto_inspect)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(120)
        self._preview_timer.timeout.connect(self._update_preview)
        self._build()
        self._connect_signals()
        self._load_quality_defaults()
        self._apply_enabled_state()
        self._refresh_ffmpeg_state()
        self._update_url_state()
        self._update_quality_summary()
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
        root.addWidget(self._build_extras_row())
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
        err_text.setSpacing(4)
        self.meta_error_title = label("Could not inspect link", "h3", wrap=True)
        self.meta_error_message = label("", "muted", wrap=True)
        err_text.addWidget(self.meta_error_title)
        err_text.addWidget(self.meta_error_message)
        err_actions = QHBoxLayout()
        err_actions.setSpacing(6)
        self.meta_retry_button = IconButton("Retry", "refresh", self._theme, color_key="text", variant="secondary")
        self.meta_retry_button.clicked.connect(self._retry_inspect)
        self.meta_details_button = IconButton("Technical details", "info", self._theme, color_key="text_muted", variant="ghost")
        self.meta_details_button.clicked.connect(self._toggle_meta_details)
        err_actions.addWidget(self.meta_retry_button)
        err_actions.addWidget(self.meta_details_button)
        err_actions.addStretch(1)
        err_text.addLayout(err_actions)
        self.meta_error_detail = label("", "code_hint", wrap=True)
        self.meta_error_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.meta_error_detail.hide()
        err_text.addWidget(self.meta_error_detail)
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
        playlist_controls = QHBoxLayout()
        playlist_controls.setSpacing(8)
        self.playlist_search = QLineEdit()
        self.playlist_search.setPlaceholderText("Search playlist titles, channels, IDs…")
        self.playlist_search.setClearButtonEnabled(True)
        self.playlist_sort_combo = QComboBox()
        self.playlist_sort_combo.addItem("Sort: index (ascending)", "index")
        self.playlist_sort_combo.addItem("Sort: index (descending)", "index_desc")
        self.playlist_sort_combo.addItem("Sort: duration (shortest first)", "duration_asc")
        self.playlist_sort_combo.addItem("Sort: duration (longest first)", "duration_desc")
        self.playlist_select_all_button = QPushButton("Select all")
        self.playlist_select_all_button.setProperty("variant", "secondary")
        self.playlist_clear_button = QPushButton("Clear")
        self.playlist_clear_button.setProperty("variant", "ghost")
        playlist_controls.addWidget(self.playlist_search, 1)
        playlist_controls.addWidget(self.playlist_sort_combo)
        playlist_controls.addWidget(self.playlist_select_all_button)
        playlist_controls.addWidget(self.playlist_clear_button)
        p_layout.addLayout(playlist_controls)
        self.entries_table = QTableWidget(0, 9)
        self.entries_table.setHorizontalHeaderLabels([
            "#", "Title", "Duration", "Uploader / channel", "Availability",
            "Video ID", "Estimated size", "Thumbnail", "URL",
        ])
        self.entries_table.verticalHeader().setVisible(False)
        self.entries_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.entries_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.entries_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.entries_table.setShowGrid(False)
        self.entries_table.setMinimumHeight(220)
        self.entries_table.verticalHeader().setDefaultSectionSize(34)
        e_header = self.entries_table.horizontalHeader()
        e_header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        e_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        e_header.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        p_layout.addWidget(self.entries_table)
        self.playlist_selection_summary = label("", "muted", wrap=True)
        p_layout.addWidget(self.playlist_selection_summary)
        self.playlist_selection_status = label("", "faint", wrap=True)
        p_layout.addWidget(self.playlist_selection_status)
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

    def _build_format_row(self) -> QWidget:
        container_widget = QWidget()
        root = QVBoxLayout(container_widget)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(16)

        format_card = card()
        fl = QVBoxLayout(format_card)
        fl.setContentsMargins(18, 16, 18, 16)
        fl.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(11)
        head.addWidget(IconTile("sliders", self._theme, color_key="accent", tile_key="accent_soft", size=36, icon_size=18))
        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        title_col.addWidget(label("Format & quality", "h2"))
        title_col.addWidget(label(
            "Available qualities are detected from the link itself. Pick what you want and YTDL Studio selects compatible streams automatically.",
            "muted", wrap=True,
        ))
        head.addLayout(title_col, 1)
        self.audio_only_check = QPushButton("Audio only")
        self.audio_only_check.setProperty("variant", "seg")
        self.audio_only_check.setCheckable(True)
        self.audio_only_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.audio_only_check.setToolTip("Download the best audio stream without video. Audio extraction and conversion use FFmpeg.")
        head.addWidget(self.audio_only_check, 0, Qt.AlignmentFlag.AlignTop)
        fl.addLayout(head)

        res_head = QHBoxLayout()
        res_head.addWidget(label("Available quality", "field_label"))
        self.quality_source_label = label(
            "Paste a link to discover the resolutions and formats it actually offers.",
            "faint", wrap=True,
        )
        res_head.addWidget(self.quality_source_label, 1)
        fl.addLayout(res_head)

        self.quality_placeholder = label(
            "No media inspected yet. Enter a valid link — available qualities will load automatically.",
            "muted", wrap=True,
        )
        fl.addWidget(self.quality_placeholder)

        self.quality_loading = QFrame()
        self.quality_loading.setProperty("role", "panel")
        loading_layout = QHBoxLayout(self.quality_loading)
        loading_layout.setContentsMargins(12, 10, 12, 10)
        loading_layout.setSpacing(9)
        loading_layout.addWidget(IconTile("refresh", self._theme, color_key="accent", tile_key="accent_soft", size=30, icon_size=15))
        self.quality_loading_label = label("Loading available qualities from the link…", "muted", wrap=True)
        loading_layout.addWidget(self.quality_loading_label, 1)
        self.quality_loading.hide()
        fl.addWidget(self.quality_loading)

        self.quality_error_panel = QFrame()
        self.quality_error_panel.setProperty("role", "banner")
        self.quality_error_panel.setProperty("tone", "danger")
        qerror_layout = QHBoxLayout(self.quality_error_panel)
        qerror_layout.setContentsMargins(12, 10, 12, 10)
        qerror_layout.setSpacing(9)
        qerror_layout.addWidget(IconTile("alert_circle", self._theme, color_key="danger", tile_key="danger_soft", size=30, icon_size=15), 0, Qt.AlignmentFlag.AlignTop)
        qerror_text = QVBoxLayout()
        qerror_text.setSpacing(2)
        self.quality_error_title = label("Could not load available formats", "h3", wrap=True)
        self.quality_error_message = label("", "muted", wrap=True)
        qerror_text.addWidget(self.quality_error_title)
        qerror_text.addWidget(self.quality_error_message)
        qerror_layout.addLayout(qerror_text, 1)
        self.quality_retry_button = IconButton("Retry", "refresh", self._theme, color_key="text", variant="secondary")
        self.quality_retry_button.clicked.connect(self._retry_inspect)
        qerror_layout.addWidget(self.quality_retry_button, 0, Qt.AlignmentFlag.AlignTop)
        self.quality_error_panel.hide()
        fl.addWidget(self.quality_error_panel)

        self.resolution_container = QWidget()
        resolution_container_layout = QVBoxLayout(self.resolution_container)
        resolution_container_layout.setContentsMargins(0, 0, 0, 0)
        resolution_container_layout.setSpacing(8)
        self.resolution_group = QButtonGroup(self)
        self.resolution_group.setExclusive(True)
        self.resolution_buttons: dict[int | None, QPushButton] = {}
        self.resolution_grid = QGridLayout()
        self.resolution_grid.setHorizontalSpacing(8)
        self.resolution_grid.setVerticalSpacing(8)
        resolution_container_layout.addLayout(self.resolution_grid)
        self.resolution_container.hide()
        fl.addWidget(self.resolution_container)

        self.other_formats_container = QWidget()
        other_layout = QVBoxLayout(self.other_formats_container)
        other_layout.setContentsMargins(0, 0, 0, 0)
        other_layout.setSpacing(4)
        other_layout.addWidget(label("Other available formats", "field_label"))
        self.other_format_combo = self._combo([])
        self.other_format_combo.setToolTip(
            "Specific streams reported by yt-dlp, including alternate codecs, frame rates and duplicate resolutions."
        )
        other_layout.addWidget(self.other_format_combo)
        self.other_format_detail = label("", "faint", wrap=True)
        other_layout.addWidget(self.other_format_detail)
        self.other_formats_container.hide()
        fl.addWidget(self.other_formats_container)

        controls_grid = QGridLayout()
        controls_grid.setHorizontalSpacing(12)
        controls_grid.setVerticalSpacing(10)
        for column in range(3):
            controls_grid.setColumnStretch(column, 1)

        self.frame_rate_combo = self._combo([
            ("" if value is None else str(value), text) for value, text in FRAME_RATE_CHOICES
        ])
        self.video_codec_combo = self._combo(list(VIDEO_CODEC_CHOICES))
        self.container_combo = self._combo(list(CONTAINER_CHOICES))
        self.audio_quality = self._combo(list(AUDIO_QUALITY_CHOICES))
        self.audio_codec_combo = self._combo(list(AUDIO_CODEC_CHOICES))

        self._add_quality_field(
            controls_grid, 0, 0, "Frame rate", self.frame_rate_combo,
            "Maximum frame rate. Auto accepts any rate; the best stream at or below the limit is preferred.",
        )
        self._add_quality_field(
            controls_grid, 0, 1, "Video codec", self.video_codec_combo,
            "Prefer streams encoded with this codec. If it is unavailable, yt-dlp falls back to the best available codec. Selecting a codec never transcodes the video.",
        )
        self._add_quality_field(
            controls_grid, 0, 2, "Container", self.container_combo,
            "Output container used when separate video and audio streams are merged with FFmpeg. Auto lets yt-dlp choose; codecs are not re-encoded.",
        )
        self._add_quality_field(
            controls_grid, 1, 0, "Audio quality", self.audio_quality,
            "Audio bitrate ceiling for stream selection and extracted audio. Best Available keeps the source's highest quality.",
        )
        self._add_quality_field(
            controls_grid, 1, 1, "Audio codec", self.audio_codec_combo,
            "Prefer this audio codec when selecting an audio stream. No conversion is applied unless an extracted audio format is chosen below.",
        )
        fl.addLayout(controls_grid)
        fl.addWidget(label(
            "Codec and frame-rate choices prefer matching streams and fall back when unavailable — they do not transcode the download.",
            "faint", wrap=True,
        ))

        self.quality_summary_panel = QFrame()
        self.quality_summary_panel.setProperty("role", "panel")
        summary_layout = QHBoxLayout(self.quality_summary_panel)
        summary_layout.setContentsMargins(12, 10, 12, 10)
        summary_layout.setSpacing(10)
        summary_layout.addWidget(
            IconTile("check_circle", self._theme, color_key="success", tile_key="success_soft", size=32, icon_size=16),
            0, Qt.AlignmentFlag.AlignTop,
        )
        summary_text = QVBoxLayout()
        summary_text.setSpacing(2)
        summary_text.addWidget(label("Selected download configuration", "field_label"))
        self.quality_summary = label("", "h3", wrap=True)
        summary_text.addWidget(self.quality_summary)
        self.quality_summary_detail = label("", "faint", wrap=True)
        summary_text.addWidget(self.quality_summary_detail)
        self.quality_warning = label("", "", wrap=True)
        self.quality_warning.hide()
        summary_text.addWidget(self.quality_warning)
        summary_layout.addLayout(summary_text, 1)
        fl.addWidget(self.quality_summary_panel)

        self.advanced_section = CollapsibleSection(
            "Advanced format options", self._theme,
            subtitle="Power-user overrides. Leave these empty or on their defaults to use the quality controls above. Changes here take precedence over the visual controls.",
            expanded=False,
        )
        agrid = QGridLayout()
        agrid.setHorizontalSpacing(12)
        agrid.setVerticalSpacing(9)
        agrid.setColumnStretch(1, 1)
        self.custom_selector = QLineEdit()
        self.custom_selector.setProperty("mono", "true")
        self.custom_selector.setPlaceholderText("Leave empty to use automatic selection")
        self.custom_selector.setToolTip("Advanced: a custom yt-dlp -f format selector. Overrides the resolution and codec controls above when set.")
        agrid.addWidget(label("Custom yt-dlp selector", "field_label"), 0, 0)
        agrid.addWidget(self.custom_selector, 0, 1)

        self.format_sort = QLineEdit()
        self.format_sort.setProperty("mono", "true")
        self.format_sort.setPlaceholderText("res:1080,fps,br — optional yt-dlp -S sort fields")
        self.format_sort.setToolTip("Advanced: passed to yt-dlp -S to fine-tune stream ordering without changing the selected format expression.")
        agrid.addWidget(label("Format sort (-S)", "field_label"), 1, 0)
        agrid.addWidget(self.format_sort, 1, 1)

        self.merge_combo = self._combo([("", "Use the Container control")] + [(c, c.upper()) for c in SUPPORTED_CONTAINERS])
        self.merge_combo.setToolTip("Advanced: overrides the Container control when merging separate video and audio streams.")
        agrid.addWidget(label("Custom merge container", "field_label"), 2, 0)
        agrid.addWidget(self.merge_combo, 2, 1)
        self.advanced_section.body_layout.addLayout(agrid)
        self.advanced_section.body_layout.addWidget(label("Generated selector (read-only)", "field_label"))
        self.effective_selector_label = label("", "code_hint", wrap=True)
        self.effective_selector_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.advanced_section.body_layout.addWidget(self.effective_selector_label)
        fl.addWidget(self.advanced_section)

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

        root.addWidget(format_card)
        root.addWidget(output_card)
        return container_widget

    def _add_quality_field(
        self, grid: QGridLayout, row: int, column: int, title: str, combo: QComboBox, tooltip: str,
    ) -> None:
        holder = QVBoxLayout()
        holder.setSpacing(4)
        field_label = label(title, "field_label")
        field_label.setToolTip(tooltip)
        combo.setToolTip(tooltip)
        holder.addWidget(field_label)
        holder.addWidget(combo)
        grid.addLayout(holder, row, column)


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
        head.addWidget(label("Audio extraction & post-processing", "h2"), 1)
        al.addLayout(head)
        al.addWidget(label("Enable “Audio only” in Format & quality to extract and optionally convert the soundtrack.", "faint", wrap=True))
        agrid = QGridLayout()
        agrid.setHorizontalSpacing(12)
        agrid.setVerticalSpacing(9)
        agrid.setColumnStretch(1, 1)
        self.audio_format = self._combo([(fmt, fmt.upper() if fmt != "best" else "Keep original (no conversion)") for fmt in SUPPORTED_AUDIO_FORMATS])
        self.audio_format.setCurrentIndex(max(self.audio_format.findData(self._app.settings.get_str("download.audio_format", "mp3")), 0))
        self.audio_format.setToolTip("Target format only when extracting audio. Choosing an audio codec in Format & quality prefers a stream and does not convert it.")
        agrid.addWidget(label("Extracted audio format", "field_label"), 0, 0)
        agrid.addWidget(self.audio_format, 0, 1)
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
        self.write_subs_check = QCheckBox(self)
        self.write_subs_check.hide()
        self.write_auto_subs_check = QCheckBox(self)
        self.write_auto_subs_check.hide()
        self.subtitle_mode = QComboBox()
        self.subtitle_mode.addItem("Off", "off")
        self.subtitle_mode.addItem("Manual subtitles", "manual")
        self.subtitle_mode.addItem("Auto-generated captions", "auto")
        self.subtitle_mode.addItem("Manual + auto-generated", "both")
        self.all_subs_check = QCheckBox("All available languages")
        self.embed_subs_check = QCheckBox("Embed subtitles into video")
        self.subs_only_check = QCheckBox("Subtitles only (skip video/audio)")
        mode_row = QHBoxLayout()
        mode_row.setSpacing(10)
        mode_row.addWidget(label("Subtitle source", "field_label"))
        mode_row.addWidget(self.subtitle_mode, 1)
        sl.addLayout(mode_row)
        checks_row = QGridLayout()
        checks_row.setHorizontalSpacing(16)
        checks_row.setVerticalSpacing(6)
        checks_row.addWidget(self.all_subs_check, 0, 0)
        checks_row.addWidget(self.embed_subs_check, 0, 1)
        checks_row.addWidget(self.subs_only_check, 1, 0, 1, 2)
        sl.addLayout(checks_row)
        lang_header = QHBoxLayout()
        lang_header.setSpacing(6)
        lang_header.addWidget(label("Languages offered by this media", "field_label"), 1)
        self.sub_select_all_button = QPushButton("All")
        self.sub_select_all_button.setProperty("variant", "ghost")
        self.sub_clear_button = QPushButton("Clear")
        self.sub_clear_button.setProperty("variant", "ghost")
        lang_header.addWidget(self.sub_select_all_button)
        lang_header.addWidget(self.sub_clear_button)
        sl.addLayout(lang_header)
        self.subtitle_languages_list = QListWidget()
        self.subtitle_languages_list.setMinimumHeight(112)
        self.subtitle_languages_list.setToolTip("Inspect a link to list the real subtitle languages, manual/auto flags, and formats reported by yt-dlp.")
        sl.addWidget(self.subtitle_languages_list)
        sgrid = QGridLayout()
        sgrid.setHorizontalSpacing(12)
        sgrid.setVerticalSpacing(9)
        sgrid.setColumnStretch(1, 1)
        self.sub_langs = QLineEdit()
        self.sub_langs.setProperty("mono", "true")
        self.sub_langs.setPlaceholderText("en,es,fr (or select languages above)")
        self.sub_langs.setText(self._app.settings.get_str("download.subtitle_languages", "en"))
        self.sub_format = self._combo(subtitle_format_choices())
        self.sub_convert = self._combo(
            [("", "Keep original")] + [(fmt, fmt.upper()) for fmt in CONVERTIBLE_SUBTITLE_FORMATS]
        )
        sgrid.addWidget(label("Selected codes", "field_label"), 0, 0)
        sgrid.addWidget(self.sub_langs, 0, 1)
        sgrid.addWidget(label("Preferred format", "field_label"), 1, 0)
        sgrid.addWidget(self.sub_format, 1, 1)
        sgrid.addWidget(label("Convert to", "field_label"), 2, 0)
        sgrid.addWidget(self.sub_convert, 2, 1)
        sl.addLayout(sgrid)
        self.subtitle_status = label("", "faint", wrap=True)
        sl.addWidget(self.subtitle_status)

        row.addWidget(audio_card, 1)
        row.addWidget(subs_card, 1)
        return row_widget

    # ---------------------------------------------------------------- extras row
    def _build_extras_row(self) -> QFrame:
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
        return extras_card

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

    def _icon_button(self, text: str, icon_name: str, variant: str, color_key: str, slot) -> IconButton:
        button = IconButton(text, icon_name, self._theme, color_key=color_key, variant=variant)
        button.clicked.connect(slot)
        return button

    # ------------------------------------------------------------------- signals
    def _connect_signals(self) -> None:
        self.url_edit.textChanged.connect(self._on_url_changed)
        self.custom_selector.textChanged.connect(self._on_quality_changed)
        self.format_sort.textChanged.connect(self._schedule_preview)
        self.merge_combo.currentIndexChanged.connect(self._on_quality_changed)
        self.container_combo.currentIndexChanged.connect(self._on_quality_changed)
        self.frame_rate_combo.currentIndexChanged.connect(self._on_quality_changed)
        self.video_codec_combo.currentIndexChanged.connect(self._on_quality_changed)
        self.audio_codec_combo.currentIndexChanged.connect(self._on_quality_changed)
        self.output_dir.textChanged.connect(self._schedule_preview)
        self.output_template.textChanged.connect(self._schedule_preview)
        self.audio_format.currentIndexChanged.connect(self._on_audio_changed)
        self.audio_quality.currentIndexChanged.connect(self._on_audio_changed)
        self.audio_only_check.toggled.connect(self._on_audio_only_toggled)
        self.other_format_combo.currentIndexChanged.connect(self._on_other_format_changed)
        self.embed_thumbnail_check.toggled.connect(self._schedule_preview)
        self.embed_metadata_check.toggled.connect(self._schedule_preview)
        self.write_thumbnail_check.toggled.connect(self._schedule_preview)
        self.write_description_check.toggled.connect(self._schedule_preview)
        self.write_info_json_check.toggled.connect(self._schedule_preview)
        self.subtitle_mode.currentIndexChanged.connect(self._on_subtitle_mode_changed)
        self.all_subs_check.toggled.connect(self._on_subtitle_controls_changed)
        self.embed_subs_check.toggled.connect(self._on_subtitle_controls_changed)
        self.subs_only_check.toggled.connect(self._on_subtitle_controls_changed)
        self.sub_langs.textChanged.connect(self._on_sub_langs_changed)
        self.sub_format.currentIndexChanged.connect(self._on_subtitle_controls_changed)
        self.sub_convert.currentIndexChanged.connect(self._on_subtitle_controls_changed)
        self.subtitle_languages_list.itemChanged.connect(self._on_subtitle_list_changed)
        self.sub_select_all_button.clicked.connect(self._select_all_subtitle_languages)
        self.sub_clear_button.clicked.connect(self._clear_subtitle_languages)
        self.playlist_search.textChanged.connect(self._on_playlist_search_changed)
        self.playlist_sort_combo.currentIndexChanged.connect(self._on_playlist_sort_changed)
        self.playlist_select_all_button.clicked.connect(self._select_all_playlist_items)
        self.playlist_clear_button.clicked.connect(self._clear_playlist_selection)
        self.extra_args.textChanged.connect(self._schedule_preview)
        self.raw_cli_check.toggled.connect(self._on_raw_toggled)
        self.formats_table.itemSelectionChanged.connect(self._on_format_selection_changed)
        self.formats_table.cellDoubleClicked.connect(lambda row, col: self._use_selected_format())
        self.entries_table.itemSelectionChanged.connect(self._on_entry_selection_changed)
        self.entries_table.cellDoubleClicked.connect(lambda row, col: self._use_selected_entry())
        self.entries_table.itemChanged.connect(self._on_entry_item_changed)

        self._app.metadata_extractor.finished.connect(self._on_metadata_finished)
        self._app.metadata_extractor.failed.connect(self._on_metadata_failed)
        self._app.ffmpeg.changed.connect(self._refresh_ffmpeg_state)
        self._app.events.settings_changed.connect(self._on_settings_changed)
        self._app.events.engine_changed.connect(self._on_engine_changed)

    # ------------------------------------------------------------------ quality
    def _load_quality_defaults(self) -> None:
        settings = self._app.settings
        preferred = normalize_resolution(settings.get_str("download.quality", "Best available"))
        self._preferred_quality_key = f"height:{preferred}" if preferred else "best"
        self._quality_key = "best"
        frame_rate = normalize_frame_rate(settings.get_str("download.frame_rate", ""))
        self._set_combo_data(self.frame_rate_combo, "" if frame_rate is None else str(frame_rate))
        self._set_combo_data(
            self.video_codec_combo, normalize_video_codec(settings.get_str("download.video_codec", ""))
        )
        self._set_combo_data(
            self.audio_codec_combo, normalize_audio_codec(settings.get_str("download.audio_codec", ""))
        )
        container = settings.get_str("download.container", "").strip().lower()
        self._set_combo_data(
            self.container_combo, container if container in {"mp4", "mkv", "webm"} else ""
        )
        raw_quality = settings.get_str("download.audio_quality", "0")
        quality_value = raw_quality.strip().lower()
        if self.audio_quality.findData(quality_value) < 0:
            quality_value = normalize_audio_quality(raw_quality) or "0"
        self._set_combo_data(self.audio_quality, quality_value)

    def _set_combo_data(self, combo: QComboBox, value: str) -> None:
        index = combo.findData(value)
        combo.setCurrentIndex(max(index, 0))

    def _clear_quality_buttons(self) -> None:
        for button in list(self._quality_buttons.values()):
            self.resolution_group.removeButton(button)
            button.deleteLater()
        self._quality_buttons.clear()
        self.resolution_buttons.clear()
        while self.resolution_grid.count():
            item = self.resolution_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _key_label(self, key: str) -> str:
        if key == "best":
            return "Best Available"
        if key == "audio":
            return "Audio only"
        if key.startswith("height:"):
            height = normalize_resolution(key.split(":", 1)[1])
            return resolution_label(height)
        if key.startswith("format:"):
            choice = self._catalog.choice_for_key(key)
            return choice.label if choice else f"Format {key.split(':', 1)[1]}"
        return key

    def _render_catalog(self, catalog: FormatCatalog, *, notify_fallback: bool = False) -> None:
        old_key = self._quality_key
        old_choice = self._catalog.choice_for_key(old_key)
        old_label = old_choice.label if old_choice is not None else self._key_label(old_key)
        self._catalog = catalog
        self._clear_quality_buttons()

        self.other_format_combo.blockSignals(True)
        self.other_format_combo.clear()
        if not catalog.is_empty:
            self.other_format_combo.addItem("Choose a specific format (optional)", "")
            for choice in catalog.other_choices:
                label = f"{choice.label} — {choice.detail}" if choice.detail else choice.label
                self.other_format_combo.addItem(label, choice.key)
        self.other_format_combo.blockSignals(False)
        self.other_format_detail.setText("")

        if catalog.is_empty:
            self.resolution_container.hide()
            self.other_formats_container.hide()
            self.quality_placeholder.show()
            self._update_quality_summary()
            return

        old_exists = catalog.choice_for_key(old_key) is not None
        target_key = old_key if old_exists else None
        fell_back = False
        if (
            not self._quality_user_selected
            and self._preferred_quality_key != "best"
            and catalog.choice_for_key(self._preferred_quality_key) is not None
        ):
            # Honour the configured preferred resolution when the user has
            # not made an explicit selection on this link.
            target_key = self._preferred_quality_key
        if target_key is None:
            target_key = catalog.default_choice.key if catalog.default_choice is not None else "best"
            fell_back = bool(old_key and old_key != "best" and not old_exists)

        primary = [c for c in catalog.choices if c.category in {"best", "video", "audio"}]
        columns = 5
        for index, choice in enumerate(primary):
            text = self._choice_button_text(choice)
            button = QPushButton(text)
            button.setProperty("variant", "quality")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setAccessibleName(f"Quality {choice.label}")
            tip = f"{choice.label}: {choice.detail}" if choice.detail else choice.label
            button.setToolTip(tip)
            button.clicked.connect(lambda checked=False, k=choice.key: self._on_quality_button_clicked(k))
            self.resolution_group.addButton(button)
            self._quality_buttons[choice.key] = button
            if choice.category == "video" and choice.height:
                self.resolution_buttons[choice.height] = button
            elif choice.category == "best":
                self.resolution_buttons[None] = button
            self.resolution_grid.addWidget(button, index // columns, index % columns)
        for column in range(columns):
            self.resolution_grid.setColumnStretch(column, 1)

        self.quality_placeholder.hide()
        self.quality_loading.hide()
        self.quality_error_panel.hide()
        self.resolution_container.show()
        self.other_formats_container.setVisible(bool(catalog.other_choices))
        heights = ", ".join(f"{height}p" for height in catalog.available_heights)
        format_count = len(catalog.other_choices)
        source = f"{format_count} format{'s' if format_count != 1 else ''} detected"
        if heights:
            source += f" · resolutions offered: {heights}"
        elif catalog.audio_choice is not None:
            source += " · audio only source"
        self.quality_source_label.setText(source)

        self._select_quality_key(target_key, user=False, update=False)
        if fell_back:
            message = f"{old_label} is not available for this link. Switched to Best Available."
            self._quality_fallback_message = message
            if notify_fallback:
                self.action_status.setText(message)
                self._app.events.notification.emit("info", "Quality selection updated", message)
        elif notify_fallback:
            self._quality_fallback_message = ""
        self._apply_enabled_state()
        self._update_quality_summary()

    def _choice_button_text(self, choice: FormatChoice) -> str:
        if choice.category == "audio":
            primary = "Audio only"
        elif choice.category == "best":
            primary = "Best available"
        else:
            primary = choice.label
        secondary_parts: list[str] = []
        if choice.category != "video" and choice.height:
            secondary_parts.append(f"{choice.height}p")
        if choice.fps:
            secondary_parts.append(f"{choice.fps:g} FPS")
        codecs = build_format_detail(vcodec=choice.vcodec, acodec=choice.acodec)
        if codecs:
            secondary_parts.append(codecs)
        if choice.dynamic_range and choice.dynamic_range.lower() not in {"sdr", "none"}:
            secondary_parts.append(choice.dynamic_range)
        if choice.ext:
            secondary_parts.append(choice.ext.upper())
        if choice.filesize:
            secondary_parts.append(format_bytes(choice.filesize))
        elif choice.bitrate:
            secondary_parts.append(f"{choice.bitrate:.0f} kbps")
        if secondary_parts:
            return f"{primary}\n{' · '.join(secondary_parts)}"
        return primary

    def _select_quality_key(self, key: str, *, user: bool = False, update: bool = True) -> None:
        if self._catalog.choices and self._catalog.choice_for_key(key) is None:
            key = "best"
        choice = self._catalog.choice_for_key(key)
        self._quality_key = key
        if key == "best":
            self._resolution = None
        elif key.startswith("height:"):
            self._resolution = normalize_resolution(key.split(":", 1)[1])
        elif choice is not None and choice.category == "video":
            self._resolution = choice.height
        else:
            self._resolution = None

        self.resolution_group.setExclusive(False)
        for candidate, button in self._quality_buttons.items():
            button.blockSignals(True)
            button.setChecked(candidate == key)
            button.blockSignals(False)
        self.resolution_group.setExclusive(True)

        self.other_format_combo.blockSignals(True)
        if key.startswith("format:"):
            index = self.other_format_combo.findData(key)
            self.other_format_combo.setCurrentIndex(max(index, 0))
            self.other_format_detail.setText(choice.detail if choice is not None else "")
        else:
            self.other_format_combo.setCurrentIndex(0)
            self.other_format_detail.setText("")
        self.other_format_combo.blockSignals(False)

        audio_wanted = key == "audio" or bool(choice is not None and choice.media_kind == "audio_only")
        if self.audio_only_check.isChecked() != audio_wanted:
            self.audio_only_check.blockSignals(True)
            self.audio_only_check.setChecked(audio_wanted)
            self.audio_only_check.blockSignals(False)
        if user:
            self._quality_user_selected = True
            self._quality_fallback_message = ""
        if update:
            self._apply_enabled_state()
            self._update_quality_summary()
            self._schedule_preview()

    def _select_resolution_button(self, height: int | None) -> None:
        normalized = normalize_resolution(height)
        key = "best" if normalized is None else f"height:{normalized}"
        self._select_quality_key(key, user=False, update=False)
        self._resolution = normalized

    def _selected_resolution(self) -> int | None:
        if self._quality_key.startswith("height:"):
            return normalize_resolution(self._quality_key.split(":", 1)[1])
        choice = self._catalog.choice_for_key(self._quality_key)
        if choice is not None and choice.category == "video":
            return choice.height
        return normalize_resolution(getattr(self, "_resolution", None)) if self._quality_key == "best" else None

    def _on_resolution_clicked(self, height: int | None) -> None:
        key = "best" if normalize_resolution(height) is None else f"height:{normalize_resolution(height)}"
        self._select_quality_key(key, user=True, update=False)
        self._on_quality_changed()

    def _on_quality_button_clicked(self, key: str) -> None:
        self._select_quality_key(key, user=True, update=False)
        self._on_quality_changed()

    def _on_other_format_changed(self, *_args) -> None:
        key = str(self.other_format_combo.currentData() or "")
        if not key:
            if self._quality_key.startswith("format:"):
                self._select_quality_key("best", user=True, update=False)
                self._on_quality_changed()
            return
        self._select_quality_key(key, user=True, update=False)
        self._on_quality_changed()

    def _on_quality_changed(self, *_args) -> None:
        if self.audio_only_check.isChecked():
            self._preset = "audio"
        elif self.custom_selector.text().strip() or self._quality_key.startswith("format:"):
            self._preset = "custom"
        elif self._quality_key.startswith("height:"):
            self._preset = "resolution"
        else:
            self._preset = "best"
        self._apply_enabled_state()
        self._update_quality_summary()
        self._schedule_preview()

    def _update_quality_summary(self) -> None:
        if not hasattr(self, "quality_summary"):
            return
        raw = self.raw_cli_check.isChecked()
        choice = self._catalog.choice_for_key(self._quality_key)
        loading = self._busy or self._inspect_request_id is not None
        if raw:
            summary = "Raw CLI mode"
            detail = "Format options are ignored; the per-task arguments below are passed verbatim."
        elif loading and self._metadata is None:
            summary = "Loading available formats…"
            detail = "Inspecting the link with yt-dlp. Choose Best available if you do not want to wait."
        elif self._metadata is None:
            if self._last_inspection_error is not None:
                summary = "Format detection failed"
                detail = "Use Retry above or adjust authentication/network settings, then inspect the link again."
            else:
                summary = self._key_label(self._quality_key)
                detail = "Available qualities will load automatically from the link. Best Available works without inspection."
        elif choice is not None:
            summary = choice.label
            detail = choice.detail or "Selected from the formats reported by yt-dlp."
            if choice.category == "audio":
                detail = f"{audio_quality_label(self.audio_quality.currentData())} · {detail}"
        else:
            summary = self._key_label(self._quality_key)
            detail = "Selected format is not present in the latest inspection."
        self.quality_summary.setText(summary)
        self.quality_summary_detail.setText(detail)
        if hasattr(self, "effective_selector_label"):
            self.effective_selector_label.setText(self._current_selector())

        warnings: list[str] = []
        if self._quality_fallback_message:
            warnings.append(self._quality_fallback_message)
        if self.custom_selector.text().strip() and not raw:
            warnings.append("The advanced custom selector overrides the visual quality choice.")
        ffmpeg = self._app.ffmpeg.info.available
        if not ffmpeg:
            warnings.append(
                "FFmpeg was not detected. Separate video and audio streams cannot be merged, so single-file formats are preferred."
            )
        if self._metadata is not None and choice is not None and choice.category in {"best", "video"}:
            if self._metadata.formats and not any(fmt.has_audio for fmt in self._metadata.formats):
                warnings.append("No audio stream was reported for this link; the result may be video-only.")
            if choice.requires_ffmpeg and not ffmpeg:
                warnings.append("This selection needs FFmpeg to merge separate streams; configure it in Settings → Dependencies.")
        warning_text = " ".join(dict.fromkeys(warnings))
        self.quality_warning.setText(warning_text)
        self.quality_warning.setVisible(bool(warning_text))
        self.quality_warning.setStyleSheet(f"color: {self._theme.color('warning')};")

    def _apply_preset(self, key: str) -> None:
        """Compatibility helper for the legacy preset vocabulary."""

        if key == "audio":
            self._select_quality_key("audio", user=True, update=False)
        elif key == "best":
            self._select_quality_key("best", user=True, update=False)
        elif key in {"1080", "720"}:
            height_key = f"height:{int(key)}"
            if self._catalog.choice_for_key(height_key) is not None:
                self._select_quality_key(height_key, user=True, update=False)
            else:
                self._select_quality_key("best", user=True, update=False)
        elif key == "custom":
            self.advanced_section.set_expanded(True)
        self._apply_enabled_state()
        self._on_quality_changed()

    def _on_audio_only_toggled(self, checked: bool) -> None:
        if checked:
            self._select_quality_key("audio", user=True, update=False)
        elif self._quality_key == "audio":
            self._select_quality_key("best", user=True, update=False)
        self._apply_enabled_state()
        self._update_audio_hint()
        self._update_quality_summary()
        self._schedule_preview()

    def _on_auto_subs_toggled(self, checked: bool) -> None:
        # Kept for compatibility; subtitle mode is now chosen explicitly.
        del checked
        self._schedule_preview()

    def _apply_enabled_state(self) -> None:
        raw = self.raw_cli_check.isChecked()
        audio_only = self.audio_only_check.isChecked() or self._quality_key == "audio"
        structured = not raw
        ffmpeg = self._app.ffmpeg.info.available
        metadata_has_audio = True
        if self._catalog.choices:
            metadata_has_audio = self._catalog.audio_choice is not None
        selected_choice = self._catalog.choice_for_key(self._quality_key)
        for key, button in self._quality_buttons.items():
            if key == "audio":
                button.setEnabled(structured and (metadata_has_audio or not self._catalog.choices))
            else:
                button.setEnabled(structured and not audio_only)
        self.resolution_container.setEnabled(structured and not audio_only)
        self.other_formats_container.setEnabled(structured and not audio_only and bool(self._catalog.other_choices))
        self.frame_rate_combo.setEnabled(structured and not audio_only)
        self.video_codec_combo.setEnabled(structured and not audio_only)
        self.container_combo.setEnabled(structured and not audio_only and ffmpeg)
        self.audio_quality.setEnabled(structured)
        self.audio_codec_combo.setEnabled(structured)
        self.custom_selector.setEnabled(structured)
        self.format_sort.setEnabled(structured)
        self.merge_combo.setEnabled(structured and not audio_only and ffmpeg)
        self.audio_only_check.setEnabled(
            structured and (metadata_has_audio or not self._catalog.choices or selected_choice is not None and selected_choice.media_kind == "audio_only")
        )
        self.audio_format.setEnabled(structured and audio_only)
        self.embed_thumbnail_check.setEnabled(structured)
        self.extra_args.setEnabled(True)
        self._update_subtitle_controls_state()
        self._update_audio_hint()

    def _on_raw_toggled(self, checked: bool) -> None:
        self._apply_enabled_state()
        self._update_quality_summary()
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
        if not self.isVisible():
            settings = self._app.settings
            if key == "download.quality":
                preferred = normalize_resolution(settings.get_str("download.quality", "Best available"))
                self._preferred_quality_key = f"height:{preferred}" if preferred else "best"
                if not self._quality_user_selected:
                    target = (
                        self._preferred_quality_key
                        if self._catalog.choice_for_key(self._preferred_quality_key) is not None
                        else "best"
                    )
                    self._select_quality_key(target, user=False, update=False)
            elif key == "download.frame_rate":
                self._set_combo_data(
                    self.frame_rate_combo,
                    "" if normalize_frame_rate(settings.get_str(key)) is None
                    else str(normalize_frame_rate(settings.get_str(key))),
                )
            elif key == "download.video_codec":
                self._set_combo_data(self.video_codec_combo, normalize_video_codec(settings.get_str(key)))
            elif key == "download.audio_codec":
                self._set_combo_data(self.audio_codec_combo, normalize_audio_codec(settings.get_str(key)))
            elif key == "download.container":
                container = settings.get_str(key).strip().lower()
                self._set_combo_data(
                    self.container_combo, container if container in {"mp4", "mkv", "webm"} else ""
                )
            elif key == "download.audio_quality":
                raw_quality = settings.get_str(key, "0")
                quality_value = raw_quality.strip().lower()
                if self.audio_quality.findData(quality_value) < 0:
                    quality_value = normalize_audio_quality(raw_quality) or "0"
                self._set_combo_data(self.audio_quality, quality_value)
        self._refresh_ffmpeg_state()

    def _on_engine_changed(self) -> None:
        self._update_preview()
        valid, _ = split_urls(self.url_edit.toPlainText())
        current_url = valid[0] if len(valid) == 1 else ""
        if (
            current_url
            and not self._busy
            and self._inspect_request_id is None
            and self._app.ytdlp.info.available
            and (self._metadata is None or self._metadata_url != current_url)
        ):
            self._inspect_timer.start()

    def _on_url_changed(self) -> None:
        self._update_url_state()
        self._inspect_timer.stop()
        valid, _ = split_urls(self.url_edit.toPlainText())
        current_url = valid[0] if len(valid) == 1 else ""
        if self._inspect_request_id is not None and (
            not current_url or current_url != self._inspection_url
        ):
            self._app.metadata_extractor.cancel(self._inspect_request_id)
            self._inspect_request_id = None
            self._set_busy(False)
            self._set_meta_state("idle")
            self._set_quality_loading(False)
            self.quality_placeholder.show()
            self._update_quality_summary()
            self.meta_idle_text.setText(
                "The link changed while inspecting. Formats will refresh automatically for the new link."
            )
        if self._metadata is not None or self._last_inspection_error is not None:
            shown_url = self._metadata_url or self._inspection_url
            if not current_url or not shown_url or current_url != shown_url:
                self._clear_metadata()
        if (
            current_url
            and not self._inspect_request_id
            and not self._busy
            and self._app.ytdlp.info.available
            and (self._metadata is None or self._metadata_url != current_url)
        ):
            self._inspect_timer.start()
        self._schedule_preview()

    def _auto_inspect(self) -> None:
        if self._busy or self._inspect_request_id is not None:
            return
        valid, _ = split_urls(self.url_edit.toPlainText())
        if len(valid) != 1:
            return
        url = valid[0]
        if self._metadata is not None and self._metadata_url == url:
            return
        if not self._app.ytdlp.info.available and not self._app.ytdlp.is_probing:
            return
        self._inspect(auto=True)

    def _retry_inspect(self, checked: bool = False) -> None:
        del checked
        self._inspect_timer.stop()
        if self._inspect_request_id is not None:
            return
        self._inspect(force_refresh=True)

    def _toggle_meta_details(self) -> None:
        visible = not self.meta_error_detail.isVisible()
        self.meta_error_detail.setVisible(visible and bool(self.meta_error_detail.text()))
        self.meta_details_button.setText("Hide details" if visible else "Technical details")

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
        self.meta_retry_button.setEnabled(not busy)
        self.quality_retry_button.setEnabled(not busy)
        self.add_button.setEnabled(not busy)
        self.start_first_button.setEnabled(not busy)

    def _set_quality_loading(self, loading: bool) -> None:
        self.quality_loading.setVisible(loading)
        if loading:
            self.quality_placeholder.hide()
            self.quality_error_panel.hide()
            self.resolution_container.hide()
            self.other_formats_container.hide()
            self.quality_source_label.setText("Checking the link for available resolutions and formats…")
            self._update_quality_summary()

    def _set_quality_error(self, title: str, message: str) -> None:
        self.quality_loading.hide()
        self.quality_placeholder.hide()
        self.resolution_container.hide()
        self.other_formats_container.hide()
        self.quality_error_title.setText(title)
        self.quality_error_message.setText(message)
        self.quality_error_panel.show()
        self.quality_source_label.setText("Format detection failed")
        self._update_quality_summary()

    def _apply_discovered_formats(self, meta: MediaMetadata) -> None:
        if not meta.formats:
            if meta.is_playlist or meta.entries:
                # Flat playlist inspection intentionally omits per-video
                # formats. Keep Best available active and let yt-dlp resolve
                # each item's formats when the download starts.
                ffmpeg = self._app.ffmpeg.info.available
                fallback = FormatCatalog(choices=(
                    FormatChoice(
                        key="best",
                        category="best",
                        label="Best Available",
                        selector="bv*+ba/b" if ffmpeg else "b/bv*",
                        detail="Playlist — formats are selected for each item when downloading.",
                        requires_ffmpeg=ffmpeg,
                    ),
                ))
                self.quality_loading.hide()
                self.quality_error_panel.hide()
                self._last_inspection_error = None
                self._render_catalog(fallback, notify_fallback=True)
                self.quality_source_label.setText(
                    "Playlist detected — per-item formats will be resolved during download."
                )
                return
            self._render_catalog(FormatCatalog(), notify_fallback=False)
            self._set_quality_error(
                "No formats available",
                "yt-dlp did not report any downloadable formats for this link. It may be restricted, "
                "region-locked, DRM protected, or still processing. Retry or try another link.",
            )
            return
        catalog = build_format_catalog(
            meta.formats,
            ffmpeg_available=self._app.ffmpeg.info.available,
        )
        self.quality_loading.hide()
        self.quality_error_panel.hide()
        self._last_inspection_error = None
        self._render_catalog(catalog, notify_fallback=True)

    # --------------------------------------------------------------- inspection
    def _inspect(
        self,
        checked: bool = False,
        *,
        force_refresh: bool = False,
        auto: bool = False,
    ) -> None:
        del checked
        self._inspect_timer.stop()
        if self._inspect_request_id is not None:
            return
        if len(self._valid_urls) != 1:
            if not auto:
                self.action_status.setText("Enter exactly one valid link to inspect.")
            return
        if not self._app.ytdlp.info.available and not self._app.ytdlp.is_probing:
            detail = self._app.ytdlp.info.error or "No working yt-dlp executable is configured."
            info = ErrorInfo(
                code="ytdlp_missing",
                title="yt-dlp is not available",
                message="yt-dlp must be configured before available formats can be discovered.",
                hint="Configure the yt-dlp executable in Settings → Dependencies, then retry.",
                retryable=False,
                detail=detail,
            )
            self._last_inspection_error = info
            self.meta_error_title.setText(info.title)
            self.meta_error_message.setText(f"{info.message} {info.hint}".strip())
            self.meta_error_detail.setText(detail)
            self.meta_error_detail.hide()
            self.meta_details_button.setText("Technical details")
            self.meta_details_button.setVisible(bool(detail))
            self._set_meta_state("error")
            self._render_catalog(FormatCatalog(), notify_fallback=False)
            self._set_quality_error(info.title, f"{info.message} {info.hint}".strip())
            return
        url = self._valid_urls[0]
        self._inspection_url = url
        self._last_inspection_error = None
        self.meta_error_detail.hide()
        self.meta_details_button.setText("Technical details")
        self._set_meta_state("busy")
        self._set_busy(True)
        self.inspect_button.setText("Inspecting…")
        self._render_catalog(FormatCatalog(), notify_fallback=False)
        self._set_quality_loading(True)
        request_id = self._app.start_metadata_extraction(url, force_refresh=force_refresh)
        if request_id is None:
            self._set_busy(False)
            self._set_quality_loading(False)
            info = ErrorInfo(
                code="metadata_start_failed",
                title="Could not inspect link",
                message="yt-dlp could not be started.",
                hint="Check the yt-dlp executable in Settings → Dependencies, then retry.",
                retryable=True,
                detail="Metadata inspection did not start.",
            )
            self._last_inspection_error = info
            self._set_quality_error(info.title, f"{info.message} {info.hint}".strip())
            self._set_meta_state("error")
            self.meta_error_title.setText(info.title)
            self.meta_error_message.setText(f"{info.message} {info.hint}".strip())
            self.meta_error_detail.setText(info.detail)
            self.meta_error_detail.hide()
            self.meta_details_button.setVisible(True)
            return
        self._inspect_request_id = request_id

    def _on_metadata_finished(self, request_id: str, metadata: object) -> None:
        if request_id != self._inspect_request_id:
            return
        self._inspect_request_id = None
        self._set_busy(False)
        valid, _ = split_urls(self.url_edit.toPlainText())
        current_url = valid[0] if len(valid) == 1 else ""
        if not current_url or current_url != self._inspection_url:
            # An outdated result must never overwrite a newer URL's state.
            self._set_quality_loading(False)
            return
        if not isinstance(metadata, MediaMetadata):
            self._set_quality_loading(False)
            return
        self._metadata = metadata
        self._metadata_url = self._inspection_url
        self._last_inspection_error = None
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
            message="Metadata could not be inspected for this link.",
            hint="Check the link and try again.", retryable=False, detail="",
        )
        self._last_inspection_error = info
        self.meta_error_title.setText(info.title)
        self.meta_error_message.setText(f"{info.message} {info.hint}".strip())
        detail = info.detail.strip()
        self.meta_error_detail.setText(detail)
        self.meta_error_detail.hide()
        self.meta_details_button.setText("Technical details")
        self.meta_details_button.setVisible(bool(detail))
        self._render_catalog(FormatCatalog(), notify_fallback=False)
        self._set_quality_error(info.title, f"{info.message} {info.hint}".strip())
        self._set_meta_state("error")
        self.action_status.setText(info.title)

    def _set_meta_state(self, state: str) -> None:
        self.meta_idle.setVisible(state == "idle")
        self.meta_busy.setVisible(state == "busy")
        self.meta_error.setVisible(state == "error")
        self.meta_content.setVisible(state == "content")
        if state != "error":
            self.meta_error_detail.hide()
            self.meta_details_button.setText("Technical details")

    def _clear_metadata(self) -> None:
        self._inspect_timer.stop()
        self._metadata = None
        self._metadata_url = ""
        self._inspection_url = ""
        self._last_inspection_error = None
        self._quality_fallback_message = ""
        self.meta_thumb.clear()
        self._playlist_entries = []
        self._playlist_checked = set()
        self._playlist_user_cleared = False
        if hasattr(self, "entries_table"):
            self._syncing_playlist = True
            self.entries_table.blockSignals(True)
            self.entries_table.setRowCount(0)
            self.entries_table.blockSignals(False)
            self._syncing_playlist = False
            self._update_playlist_selection_ui()
        if hasattr(self, "subtitle_languages_list"):
            self._syncing_sub_list = True
            self.subtitle_languages_list.blockSignals(True)
            self.subtitle_languages_list.clear()
            self.subtitle_languages_list.blockSignals(False)
            self._syncing_sub_list = False
            self._set_subtitle_format_choices(())
            self._update_subtitle_controls_state()
            self._update_subtitle_status()
        self._set_meta_state("idle")
        self.meta_idle_text.setText(
            "Press “Inspect link” to fetch the title, available formats, and playlist entries with yt-dlp before downloading."
        )
        self._render_catalog(FormatCatalog(), notify_fallback=False)
        self._set_quality_loading(False)
        self.quality_error_panel.hide()
        self.quality_placeholder.setText(
            "No media inspected yet. Enter a valid link — available qualities will load automatically."
        )
        self.quality_placeholder.show()
        self.quality_source_label.setText(
            "Paste a link to discover the resolutions and formats it actually offers."
        )
        self._update_quality_summary()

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
        self.meta_badges.addWidget(Badge("Playlist" if meta.is_playlist else kind_badge.title(), "accent"))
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
            if fmt.bitrate:
                details = f"{details} · {fmt.bitrate:.0f} kbps".strip(" ·")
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

        # Subtitles + playlist tables
        self._populate_subtitle_languages_from_metadata(meta)
        self._populate_entries_table(meta)
        count = len(meta.entries)
        self.meta_tabs.setTabText(1, f"Playlist ({count})" if meta.is_playlist else "Playlist")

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
        self._apply_discovered_formats(meta)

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
        key = f"format:{fmt.format_id}"
        if self._catalog.choice_for_key(key) is not None:
            self._select_quality_key(key, user=True, update=False)
            self._preset = "custom"
            self._update_quality_summary()
            self._schedule_preview()
            self.action_status.setText(
                f"Selected format {fmt.format_id} ({fmt.resolution_label}, {fmt.ext or 'auto'})."
            )
            return
        selector = exact_format_selector(fmt, ffmpeg_available=self._app.ffmpeg.info.available)
        self.custom_selector.setText(selector)
        self._preset = "custom"
        self._on_quality_changed()
        self.action_status.setText(f"Using format {fmt.format_id} ({fmt.resolution_label}, {fmt.ext or 'auto'}).")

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
            self.action_status.setText("This entry has no direct URL; inspect the playlist URL directly.")
            return
        self.url_edit.setPlainText(url)
        self.action_status.setText("Loaded the selected playlist entry as a link.")

    def _load_all_entries(self) -> None:
        if self._metadata is None:
            return
        urls = [entry.url for entry in self._metadata.entries if entry.url]
        if not urls:
            self.action_status.setText("No direct entry URLs were reported. Tick playlist entries in the Playlist tab instead.")
            return
        self.url_edit.setPlainText("\n".join(urls))
        self.action_status.setText(f"Loaded {len(urls)} playlist entries into the link box.")

    # ---------------------------------------------------------------- subtitles
    def _set_subtitle_format_choices(self, formats) -> None:
        current = str(self.sub_format.currentData() or "")
        self.sub_format.blockSignals(True)
        self.sub_format.clear()
        for value, text in subtitle_format_choices(formats):
            self.sub_format.addItem(text, value)
        index = self.sub_format.findData(current)
        self.sub_format.setCurrentIndex(index if index >= 0 else 0)
        self.sub_format.blockSignals(False)

    def _populate_subtitle_languages_from_metadata(self, meta: MediaMetadata) -> None:
        tracks = list(meta.subtitle_tracks)
        self._set_subtitle_format_choices(meta.subtitle_formats)
        try:
            desired_raw = normalize_language_list(self.sub_langs.text())
        except ValidationError:
            desired_raw = ()
        desired = {code.lower() for code in desired_raw}
        self._syncing_sub_list = True
        self.subtitle_languages_list.blockSignals(True)
        self.subtitle_languages_list.clear()
        try:
            for track in tracks:
                item = QListWidgetItem(track.description)
                item.setData(Qt.ItemDataRole.UserRole, track.language)
                item.setToolTip(
                    f"{track.label} — {track.kind_label}"
                    + (f" — formats: {', '.join(fmt.upper() for fmt in track.formats)}" if track.formats else "")
                )
                flags = item.flags() | Qt.ItemFlag.ItemIsUserCheckable
                item.setFlags(flags)
                checked = track.language.lower() in desired
                item.setCheckState(
                    Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
                )
                self.subtitle_languages_list.addItem(item)
        finally:
            self.subtitle_languages_list.blockSignals(False)
            self._syncing_sub_list = False
        if not tracks:
            self.subtitle_languages_list.setToolTip(
                "No subtitle languages were reported for this link. For playlists, languages are checked per item during download."
            )
        else:
            available = ", ".join(track.language for track in tracks[:10])
            more = "…" if len(tracks) > 10 else ""
            self.subtitle_languages_list.setToolTip(
                f"Languages reported by yt-dlp: {available}{more}"
            )
        self._update_subtitle_controls_state()
        self._update_subtitle_status()

    def _sync_subtitle_list_from_line_edit(self) -> None:
        try:
            codes = normalize_language_list(self.sub_langs.text())
        except ValidationError:
            return
        selected = {code.lower() for code in codes}
        self._syncing_sub_list = True
        self.subtitle_languages_list.blockSignals(True)
        try:
            for row in range(self.subtitle_languages_list.count()):
                item = self.subtitle_languages_list.item(row)
                code = str(item.data(Qt.ItemDataRole.UserRole) or "").lower()
                checked = code in selected
                item.setCheckState(
                    Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
                )
        finally:
            self.subtitle_languages_list.blockSignals(False)
            self._syncing_sub_list = False

    def _checked_subtitle_codes(self) -> list[str]:
        codes: list[str] = []
        for row in range(self.subtitle_languages_list.count()):
            item = self.subtitle_languages_list.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                code = str(item.data(Qt.ItemDataRole.UserRole) or "").strip()
                if code and code not in codes:
                    codes.append(code)
        return codes

    def _sync_subtitle_line_edit_from_list(self) -> None:
        codes = self._checked_subtitle_codes()
        self._syncing_sub_langs = True
        self.sub_langs.blockSignals(True)
        self.sub_langs.setText(",".join(codes))
        self.sub_langs.blockSignals(False)
        self._syncing_sub_langs = False

    def _on_subtitle_list_changed(self, _item: QListWidgetItem) -> None:
        if self._syncing_sub_list:
            return
        self._sync_subtitle_line_edit_from_list()
        self._update_subtitle_status()
        self._schedule_preview()

    def _on_sub_langs_changed(self, _text: str) -> None:
        if self._syncing_sub_langs:
            return
        if self.subtitle_languages_list.count():
            self._sync_subtitle_list_from_line_edit()
        self._update_subtitle_status()
        self._schedule_preview()

    def _select_all_subtitle_languages(self) -> None:
        codes: list[str] = []
        self._syncing_sub_list = True
        self.subtitle_languages_list.blockSignals(True)
        try:
            for row in range(self.subtitle_languages_list.count()):
                item = self.subtitle_languages_list.item(row)
                item.setCheckState(Qt.CheckState.Checked)
                code = str(item.data(Qt.ItemDataRole.UserRole) or "").strip()
                if code:
                    codes.append(code)
        finally:
            self.subtitle_languages_list.blockSignals(False)
            self._syncing_sub_list = False
        if codes:
            self._syncing_sub_langs = True
            self.sub_langs.blockSignals(True)
            self.sub_langs.setText(",".join(codes))
            self.sub_langs.blockSignals(False)
            self._syncing_sub_langs = False
        self._update_subtitle_status()
        self._schedule_preview()

    def _clear_subtitle_languages(self) -> None:
        self._syncing_sub_list = True
        self.subtitle_languages_list.blockSignals(True)
        try:
            for row in range(self.subtitle_languages_list.count()):
                self.subtitle_languages_list.item(row).setCheckState(Qt.CheckState.Unchecked)
        finally:
            self.subtitle_languages_list.blockSignals(False)
            self._syncing_sub_list = False
        self._syncing_sub_langs = True
        self.sub_langs.blockSignals(True)
        self.sub_langs.clear()
        self.sub_langs.blockSignals(False)
        self._syncing_sub_langs = False
        self._update_subtitle_status()
        self._schedule_preview()

    def _current_subtitle_options(self) -> SubtitleOptions:
        mode = str(self.subtitle_mode.currentData() or "off")
        if mode == "manual":
            write_subs, write_auto, stored_mode = True, False, "manual"
        elif mode == "auto":
            write_subs, write_auto, stored_mode = False, True, "auto"
        elif mode == "both":
            write_subs, write_auto, stored_mode = True, True, "both"
        else:
            write_subs, write_auto, stored_mode = False, False, ""
        return SubtitleOptions(
            write_subs=write_subs,
            write_auto_subs=write_auto,
            languages=self.sub_langs.text().strip() or "en",
            all_languages=self.all_subs_check.isChecked(),
            embed=self.embed_subs_check.isChecked(),
            sub_format=str(self.sub_format.currentData() or ""),
            convert_format=str(self.sub_convert.currentData() or ""),
            mode=stored_mode,
            skip_download=self.subs_only_check.isChecked(),
        )

    def _on_subtitle_mode_changed(self, *_args) -> None:
        self._on_subtitle_controls_changed()

    def _on_subtitle_controls_changed(self, *_args) -> None:
        # Keep the legacy checkbox attributes synchronized for compatibility.
        mode = str(self.subtitle_mode.currentData() or "off")
        self.write_subs_check.blockSignals(True)
        self.write_auto_subs_check.blockSignals(True)
        self.write_subs_check.setChecked(mode in {"manual", "both"})
        self.write_auto_subs_check.setChecked(mode in {"auto", "both"})
        self.write_subs_check.blockSignals(False)
        self.write_auto_subs_check.blockSignals(False)
        self._update_subtitle_controls_state()
        self._update_subtitle_status()
        self._schedule_preview()

    def _update_subtitle_controls_state(self) -> None:
        if not hasattr(self, "subtitle_mode"):
            return
        mode = str(self.subtitle_mode.currentData() or "off")
        active = mode != "off"
        raw = self.raw_cli_check.isChecked()
        structured = not raw
        all_languages = self.all_subs_check.isChecked()
        self.all_subs_check.setEnabled(structured and active)
        self.embed_subs_check.setEnabled(structured and active)
        self.subs_only_check.setEnabled(structured and (active or self.subs_only_check.isChecked()))
        self.subtitle_languages_list.setEnabled(structured and active and not all_languages)
        self.sub_langs.setEnabled(structured and active and not all_languages)
        self.sub_format.setEnabled(structured and active)
        self.sub_convert.setEnabled(structured and active)
        self.sub_select_all_button.setEnabled(structured and active and not all_languages)
        self.sub_clear_button.setEnabled(structured and active and not all_languages)

    def _update_subtitle_status(self) -> None:
        if not hasattr(self, "subtitle_status"):
            return
        if self.raw_cli_check.isChecked():
            self.subtitle_status.setText("Raw CLI mode: subtitle options below are ignored; include flags in Per-task arguments.")
            self.subtitle_status.setStyleSheet("")
            return
        options = self._current_subtitle_options()
        mode = str(self.subtitle_mode.currentData() or "off")
        try:
            validate_subtitle_options(options)
        except ValidationError as exc:
            self.subtitle_status.setText(exc.message)
            self.subtitle_status.setStyleSheet(f"color: {self._theme.color('danger')};")
            return
        if mode == "off" and not (options.all_languages or options.embed or options.convert_format):
            self.subtitle_status.setText("No subtitle download requested.")
            self.subtitle_status.setStyleSheet("")
            return
        meta = self._metadata
        if meta is not None and not (meta.is_playlist or meta.entries):
            try:
                note = validate_subtitle_selection_against_tracks(
                    options, meta.subtitle_tracks, meta.subtitle_formats
                )
            except ValidationError as exc:
                self.subtitle_status.setText(exc.message)
                self.subtitle_status.setStyleSheet(f"color: {self._theme.color('danger')};")
                return
            if note:
                self.subtitle_status.setText(note)
                self.subtitle_status.setStyleSheet(f"color: {self._theme.color('warning')};")
                return
            if not meta.subtitle_tracks:
                self.subtitle_status.setText("No subtitle languages reported for this media.")
                self.subtitle_status.setStyleSheet("")
                return
        elif meta is not None and meta.is_playlist:
            self.subtitle_status.setText(
                "Subtitle languages and formats are resolved for each selected playlist item during download."
            )
            self.subtitle_status.setStyleSheet("")
            return
        if options.all_languages:
            text = "Will request all available languages."
        else:
            codes = normalize_language_list(options.languages)
            text = "Languages: " + (", ".join(codes) if codes else "en")
            if options.skip_download:
                text += " · subtitles only (video skipped)"
            if options.convert_format:
                text += f" · convert to {options.convert_format.upper()}"
        self.subtitle_status.setText(text)
        self.subtitle_status.setStyleSheet("")

    # ------------------------------------------------------------------ playlist
    def _playlist_unavailable_map(self) -> dict[int, str]:
        unavailable: dict[int, str] = {}
        for entry in self._playlist_entries:
            if getattr(entry, "is_unavailable", False):
                unavailable[int(entry.index)] = getattr(entry, "unavailable_reason", "") or "unavailable"
        return unavailable

    def _playlist_total(self) -> int | None:
        if not self._playlist_entries:
            return None
        return max(max(int(e.index) for e in self._playlist_entries), len(self._playlist_entries))

    def _populate_entries_table(self, meta: MediaMetadata) -> None:
        entries = list(meta.entries)
        self._playlist_entries = entries
        self._playlist_user_cleared = False
        self._playlist_checked = {
            int(entry.index)
            for entry in entries
            if not getattr(entry, "is_unavailable", False)
        }
        self._render_playlist_rows()
        self._update_playlist_selection_ui()

    def _entry_sort_key(self, entry, mode: str):
        duration = getattr(entry, "duration", None)
        has_duration = duration is not None
        index = int(getattr(entry, "index", 0))
        if mode == "index_desc":
            return (-index,)
        if mode in {"duration_asc", "duration_desc"}:
            value = float(duration) if has_duration else 0.0
            if mode == "duration_asc":
                return (0 if has_duration else 1, value, index)
            return (0 if has_duration else 1, -value, index)
        return (index,)

    def _render_playlist_rows(self) -> None:
        if not hasattr(self, "entries_table"):
            return
        self._syncing_playlist = True
        self.entries_table.blockSignals(True)
        self.entries_table.setRowCount(0)
        try:
            entries = list(self._playlist_entries)
            search = self.playlist_search.text().strip().lower()
            if search:
                def matches(entry) -> bool:
                    haystack = " ".join([
                        str(getattr(entry, "title", "") or ""),
                        str(getattr(entry, "uploader", "") or ""),
                        str(getattr(entry, "channel", "") or ""),
                        str(getattr(entry, "media_id", "") or ""),
                        str(getattr(entry, "url", "") or ""),
                        str(getattr(entry, "availability_label", "") or ""),
                    ]).lower()
                    return search in haystack
                entries = [entry for entry in entries if matches(entry)]
            mode = str(self.playlist_sort_combo.currentData() or "index")
            if mode == "index_desc":
                entries.sort(key=lambda e: self._entry_sort_key(e, mode))
            elif mode in {"duration_asc", "duration_desc"}:
                entries.sort(key=lambda e: self._entry_sort_key(e, mode))
            else:
                entries.sort(key=lambda e: int(getattr(e, "index", 0)))
            for entry in entries:
                row = self.entries_table.rowCount()
                self.entries_table.insertRow(row)
                index = int(getattr(entry, "index", row + 1))
                unavailable = bool(getattr(entry, "is_unavailable", False))
                index_item = QTableWidgetItem(str(index))
                index_item.setData(Qt.ItemDataRole.UserRole, entry)
                flags = index_item.flags() | Qt.ItemFlag.ItemIsUserCheckable
                if unavailable:
                    flags &= ~Qt.ItemFlag.ItemIsUserCheckable
                index_item.setFlags(flags)
                if not unavailable and index in self._playlist_checked:
                    index_item.setCheckState(Qt.CheckState.Checked)
                else:
                    index_item.setCheckState(Qt.CheckState.Unchecked)
                reason = getattr(entry, "unavailable_reason", "")
                if unavailable:
                    index_item.setToolTip(f"Unavailable: {reason or 'not downloadable'}")
                self.entries_table.setItem(row, 0, index_item)
                duration = getattr(entry, "duration", None)
                size = getattr(entry, "estimated_size", None)
                thumbnail = getattr(entry, "thumbnail_url", "")
                uploader = getattr(entry, "uploader", "") or getattr(entry, "channel", "") or "—"
                values = [
                    str(getattr(entry, "title", "") or "—"),
                    format_duration(duration) if duration else "—",
                    uploader or "—",
                    entry.availability_label if hasattr(entry, "availability_label") else (getattr(entry, "availability", "") or "Available"),
                    str(getattr(entry, "media_id", "") or "—"),
                    format_bytes(size) if size else "—",
                    "available" if thumbnail else "—",
                    str(getattr(entry, "url", "") or "—"),
                ]
                for offset, value in enumerate(values, start=1):
                    cell = QTableWidgetItem(str(value))
                    if offset == 1:
                        title = getattr(entry, "title", "") or ""
                        tip = title
                        if unavailable:
                            tip = f"{title}\nUnavailable: {reason or 'not downloadable'}"
                        cell.setToolTip(tip)
                    elif offset == 4:
                        cell.setToolTip(getattr(entry, "availability_label", "") or "")
                    elif offset == 7:
                        cell.setToolTip(thumbnail)
                    self.entries_table.setItem(row, offset, cell)
        finally:
            self.entries_table.blockSignals(False)
            self._syncing_playlist = False
        count = len(self._playlist_entries)
        if count:
            self.entries_empty_label.setText(
                f"{count} playlist entr{'y' if count == 1 else 'ies'} listed. "
                "Tick items to download or use an entry's direct link. "
                "Unavailable items cannot be selected."
            )
        else:
            self.entries_empty_label.setText(
                "This link resolves to a single media item — no playlist entries."
            )
        self.use_entry_button.setEnabled(False)
        self.load_entries_button.setEnabled(bool(self._playlist_entries))

    def _update_playlist_selection_ui(self) -> None:
        if not hasattr(self, "playlist_selection_summary"):
            return
        entries = self._playlist_entries
        if not entries:
            self.playlist_selection_summary.setText("")
            self.playlist_selection_status.setText("")
            return
        selected_entries = [
            entry for entry in entries
            if int(entry.index) in self._playlist_checked
            and not getattr(entry, "is_unavailable", False)
        ]
        total = len(entries)
        selected = len(selected_entries)
        estimated = sum(
            int(getattr(entry, "estimated_size", 0) or 0) for entry in selected_entries
        )
        parts = [f"Selected {selected} of {total} item{'s' if total != 1 else ''}"]
        if estimated:
            parts.append(f"estimated size ~{format_bytes(estimated)}")
        missing_sizes = sum(
            1 for entry in selected_entries
            if not getattr(entry, "estimated_size", None)
        )
        if selected and missing_sizes:
            parts.append(f"{missing_sizes} size unknown")
        unavailable_count = sum(
            1 for entry in entries if getattr(entry, "is_unavailable", False)
        )
        if unavailable_count:
            parts.append(f"{unavailable_count} unavailable")
        self.playlist_selection_summary.setText(" · ".join(parts))
        if self._playlist_user_cleared or not self._playlist_checked:
            self.playlist_selection_status.setText(
                "Select at least one playlist item to download."
            )
            self.playlist_selection_status.setStyleSheet(
                f"color: {self._theme.color('danger')};"
            )
            return
        self.playlist_selection_status.setText("Selection is valid.")
        self.playlist_selection_status.setStyleSheet(
            f"color: {self._theme.color('text_faint')};"
        )

    def _set_playlist_checked(self, checked: set[int], *, user_cleared: bool = False) -> None:
        self._playlist_checked = {
            int(entry.index)
            for entry in self._playlist_entries
            if int(entry.index) in checked and not getattr(entry, "is_unavailable", False)
        }
        self._playlist_user_cleared = user_cleared

    def _sync_entries_checkboxes(self) -> None:
        self._syncing_playlist = True
        self.entries_table.blockSignals(True)
        try:
            for row in range(self.entries_table.rowCount()):
                item = self.entries_table.item(row, 0)
                if item is None:
                    continue
                entry = item.data(Qt.ItemDataRole.UserRole)
                if entry is None or getattr(entry, "is_unavailable", False):
                    continue
                index = int(entry.index)
                item.setCheckState(
                    Qt.CheckState.Checked
                    if index in self._playlist_checked
                    else Qt.CheckState.Unchecked
                )
        finally:
            self.entries_table.blockSignals(False)
            self._syncing_playlist = False

    def _on_entry_item_changed(self, item: QTableWidgetItem) -> None:
        if self._syncing_playlist or item.column() != 0:
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        if entry is None or getattr(entry, "is_unavailable", False):
            return
        index = int(entry.index)
        if item.checkState() == Qt.CheckState.Checked:
            self._playlist_checked.add(index)
            self._playlist_user_cleared = False
        else:
            self._playlist_checked.discard(index)
        self._update_playlist_selection_ui()
        self._schedule_preview()

    def _on_playlist_search_changed(self, _text: str) -> None:
        if self._playlist_entries:
            self._render_playlist_rows()

    def _on_playlist_sort_changed(self, *_args) -> None:
        if self._playlist_entries:
            self._render_playlist_rows()

    def _select_all_playlist_items(self) -> None:
        available = {
            int(e.index) for e in self._playlist_entries
            if not getattr(e, "is_unavailable", False)
        }
        self._set_playlist_checked(available, user_cleared=False)
        self._sync_entries_checkboxes()
        self._update_playlist_selection_ui()
        self._schedule_preview()

    def _clear_playlist_selection(self) -> None:
        self._set_playlist_checked(set(), user_cleared=True)
        self._sync_entries_checkboxes()
        self._update_playlist_selection_ui()
        self._schedule_preview()

    # --------------------------------------------------------------------- audio
    def _refresh_ffmpeg_state(self) -> None:
        if self._metadata is not None and (
            self._metadata.formats or self._metadata.is_playlist or self._metadata.entries
        ):
            self._apply_discovered_formats(self._metadata)
        self._apply_enabled_state()
        self._update_audio_hint()
        self._update_quality_summary()
        self._schedule_preview()

    def _on_theme_changed(self, _name: str) -> None:
        self._update_audio_hint()
        self._update_url_state()
        self._update_quality_summary()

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
            quality = audio_quality_label(self.audio_quality.currentData() or "0")
            text = f"Audio will be converted to {fmt.upper()} with FFmpeg at quality: {quality}."
            if fmt not in {"mp3", "m4a", "opus", "flac"} and self.embed_thumbnail_check.isChecked():
                text += " Cover embedding may not be supported for this format."
        self.audio_hint.setText(text)
        self.audio_hint.setStyleSheet(f"color: {self._theme.color('warning' if warning else 'text_faint')};" if warning else "")

    def _on_audio_changed(self) -> None:
        self._update_audio_hint()
        self._update_quality_summary()
        self._schedule_preview()

    # ------------------------------------------------------------------ collect
    def _current_selector(self) -> str:
        ffmpeg = self._app.ffmpeg.info.available
        custom = self.custom_selector.text().strip()
        if custom:
            return FormatPreferences(mode="custom", custom_selector=custom).build_selector(ffmpeg_available=ffmpeg)
        video_codec = normalize_video_codec(self.video_codec_combo.currentData())
        audio_codec = normalize_audio_codec(self.audio_codec_combo.currentData())
        frame_rate = normalize_frame_rate(self.frame_rate_combo.currentData())
        audio_quality = normalize_audio_quality(self.audio_quality.currentData())
        choice = self._catalog.choice_for_key(self._quality_key)

        if choice is not None:
            if choice.category == "other":
                return choice.selector
            if choice.category == "audio" or self.audio_only_check.isChecked():
                if audio_codec or audio_quality:
                    return FormatPreferences(
                        mode="audio_only",
                        audio_codec=audio_codec,
                        audio_quality=audio_quality,
                    ).build_selector(ffmpeg_available=ffmpeg)
                return "ba/b"
            has_preferences = bool(video_codec or audio_codec or frame_rate or audio_quality)
            if not has_preferences:
                return choice.selector
            if choice.category == "video" and choice.height:
                return FormatPreferences(
                    mode="resolution",
                    resolution=choice.height,
                    container=self.container_combo.currentData() or "",
                    video_codec=video_codec,
                    audio_codec=audio_codec,
                    frame_rate=frame_rate,
                    audio_quality=audio_quality,
                ).build_selector(ffmpeg_available=ffmpeg)
            return FormatPreferences(
                mode="best",
                container=self.container_combo.currentData() or "",
                video_codec=video_codec,
                audio_codec=audio_codec,
                frame_rate=frame_rate,
                audio_quality=audio_quality,
            ).build_selector(ffmpeg_available=ffmpeg)

        # No inspected formats loaded yet: still produce a safe selector.
        if self.audio_only_check.isChecked():
            if audio_codec or audio_quality:
                return FormatPreferences(
                    mode="audio_only",
                    audio_codec=audio_codec,
                    audio_quality=audio_quality,
                ).build_selector(ffmpeg_available=ffmpeg)
            return "ba/b"
        if self._quality_key.startswith("height:"):
            height = normalize_resolution(self._quality_key.split(":", 1)[1])
            return FormatPreferences(
                mode="resolution",
                resolution=height,
                video_codec=video_codec,
                audio_codec=audio_codec,
                frame_rate=frame_rate,
                audio_quality=audio_quality,
            ).build_selector(ffmpeg_available=ffmpeg)
        if self._quality_key == "audio":
            return "ba/b"
        if video_codec or audio_codec or frame_rate or audio_quality:
            return FormatPreferences(
                mode="best",
                video_codec=video_codec,
                audio_codec=audio_codec,
                frame_rate=frame_rate,
                audio_quality=audio_quality,
            ).build_selector(ffmpeg_available=ffmpeg)
        return "bv*+ba/b" if ffmpeg else "b/bv*"

    def _collect_options(self) -> DownloadOptions:
        raw_tokens = tuple(parse_argument_string(self.extra_args.text())) if self.extra_args.text().strip() else ()
        audio_only = self.audio_only_check.isChecked() or self._quality_key == "audio"
        choice = self._catalog.choice_for_key(self._quality_key)
        resolution = choice.height if choice is not None and choice.category == "video" else None
        if resolution is None and self._quality_key.startswith("height:"):
            resolution = normalize_resolution(self._quality_key.split(":", 1)[1])
        frame_rate = normalize_frame_rate(self.frame_rate_combo.currentData())
        merge_override = str(self.merge_combo.currentData() or "")
        container = str(self.container_combo.currentData() or "")
        merge_container = ""
        if not audio_only:
            if self._app.ffmpeg.info.available:
                merge_container = merge_override or container
            elif merge_override:
                merge_container = merge_override
        return DownloadOptions(
            output_dir=self.output_dir.text().strip(),
            output_template=self.output_template.text().strip(),
            format_selector=self._current_selector(),
            format_sort=self.format_sort.text().strip(),
            merge_output_format=merge_container,
            audio_only=audio_only,
            audio_format=str(self.audio_format.currentData() or "mp3") if audio_only else "mp3",
            audio_quality=str(self.audio_quality.currentData() or "0"),
            embed_thumbnail=self.embed_thumbnail_check.isChecked(),
            embed_metadata=self.embed_metadata_check.isChecked(),
            write_thumbnail=self.write_thumbnail_check.isChecked(),
            write_description=self.write_description_check.isChecked(),
            write_info_json=self.write_info_json_check.isChecked(),
            subtitles=self._current_subtitle_options(),
            playlist=PlaylistOptions(
                selected_items=(
                    tuple(sorted(self._playlist_checked))
                    if self._playlist_entries else ()
                ),
            ),
            extra_args=raw_tokens,
            raw_cli=self.raw_cli_check.isChecked(),
            resolution=resolution,
            frame_rate=frame_rate,
            video_codec=normalize_video_codec(self.video_codec_combo.currentData()),
            audio_codec=normalize_audio_codec(self.audio_codec_combo.currentData()),
        )
        if not options.raw_cli:
            self._validate_structured_options_for_preview(options)
        return options

    def _validate_structured_options_for_preview(self, options: DownloadOptions) -> None:
        meta = self._metadata
        if self._playlist_entries:
            if not self._playlist_checked:
                raise ValidationError("Select at least one playlist item to download.")
            unavailable = self._playlist_unavailable_map()
            validate_playlist_options(
                options.playlist,
                total_items=self._playlist_total(),
                unavailable=unavailable,
            )
        elif options.playlist.items.strip() or options.playlist.selected_items:
            validate_playlist_options(options.playlist)
        validate_subtitle_options(options.subtitles)
        if meta is not None and not (meta.is_playlist or meta.entries):
            validate_subtitle_selection_against_tracks(
                options.subtitles, meta.subtitle_tracks, meta.subtitle_formats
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
        except (ValueError, RuntimeError, TypeError, OSError) as exc:  # pragma: no cover - defensive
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
        except (ValueError, RuntimeError, TypeError, OSError) as exc:  # pragma: no cover - defensive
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
        embedding = any(box.isChecked() for box in (self.embed_thumbnail_check, self.embed_metadata_check, self.embed_subs_check))
        if embedding and not self._app.ffmpeg.info.available and not options.raw_cli:
            return "Embedding requires FFmpeg. Install it or disable embedding."
        if options.subtitles.convert_format.strip() and not self._app.ffmpeg.info.available and not options.raw_cli:
            return "Subtitle conversion requires FFmpeg. Install it or choose Keep original."
        if options.subtitles.skip_download and options.subtitles.embed:
            return "Subtitle-only mode skips the video, so subtitles cannot be embedded. Disable embedding or include the video."
        if not (self._app.ytdlp.info.available or options.raw_cli or self._app.ytdlp.is_probing):
            return "Configure yt-dlp in Settings → Dependencies before adding downloads."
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
        except (ValueError, RuntimeError, TypeError, OSError) as exc:  # pragma: no cover - defensive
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
        self._quality_user_selected = False
        self._quality_fallback_message = ""
        self._quality_key = "best"
        self._load_quality_defaults()
        self.output_dir.clear()
        self.output_template.clear()
        self.audio_format.setCurrentIndex(max(0, self.audio_format.findData("mp3")))
        for check in (
            self.audio_only_check, self.embed_thumbnail_check, self.embed_metadata_check,
            self.write_thumbnail_check, self.write_description_check, self.write_info_json_check,
            self.write_subs_check, self.write_auto_subs_check, self.all_subs_check, self.embed_subs_check,
            self.subs_only_check,
            self.raw_cli_check,
        ):
            check.setChecked(False)
        self.subtitle_mode.setCurrentIndex(0)
        self._syncing_sub_langs = True
        self.sub_langs.blockSignals(True)
        self.sub_langs.setText("en")
        self.sub_langs.blockSignals(False)
        self._syncing_sub_langs = False
        self._syncing_sub_list = True
        self.subtitle_languages_list.blockSignals(True)
        self.subtitle_languages_list.clear()
        self.subtitle_languages_list.blockSignals(False)
        self._syncing_sub_list = False
        self._set_subtitle_format_choices(())
        self.sub_convert.setCurrentIndex(0)
        self.playlist_search.clear()
        self.playlist_sort_combo.setCurrentIndex(0)
        self._playlist_entries = []
        self._playlist_checked = set()
        self._playlist_user_cleared = False
        self._update_playlist_selection_ui()
        self._update_subtitle_controls_state()
        self._update_subtitle_status()
        self.extra_args.clear()
        self._select_quality_key("best", user=False, update=False)
        self._apply_enabled_state()
        self._update_quality_summary()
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
