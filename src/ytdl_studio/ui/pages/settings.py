"""Settings page: General, Downloads, Dependencies, Diagnostics, and About."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.core.config import (
    APP_DESCRIPTION,
    APP_NAME,
    APP_URL,
    APP_VERSION,
    SUPPORTED_AUDIO_FORMATS,
)
from ytdl_studio.core.exceptions import ValidationError
from ytdl_studio.engine.version_manager import is_newer_version
from ytdl_studio.ui.components.common import (
    Badge,
    IconButton,
    IconTile,
    PageHeader,
    card,
    hline,
    label,
)
from ytdl_studio.ui.desktop import copy_to_clipboard, open_local_path
from ytdl_studio.ui.theme import ThemeManager
from ytdl_studio.utils.formatting import format_bytes

_QUALITY_CHOICES = (
    ("0", "0 — best"), ("1", "1 — high"), ("2", "2 — good"), ("3", "3 — medium"),
    ("4", "4"), ("5", "5 — standard"), ("6", "6"), ("7", "7"), ("8", "8"), ("9", "9"), ("10", "10 — worst"),
)
_STARTUP_CHOICES = (
    ("dashboard", "Home"),
    ("new_download", "New Download"),
    ("queue", "Download Queue"),
    ("history", "History"),
    ("last", "Last opened page"),
)


class SettingsPage(QWidget):
    navigate_requested = Signal(str)

    def __init__(self, app: ApplicationContext, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._app = app
        self._theme = theme
        self._loading = False
        self._diagnostics_labels: dict[str, QLabel] = {}
        self._build()
        self._connect()
        self._load_all()
        self._refresh_dependencies()
        self._refresh_diagnostics()

    # ===================================================================== helpers
    def _make_card(self, title: str, description: str = "") -> tuple[QFrame, QVBoxLayout]:
        frame = card()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(11)
        if title:
            layout.addWidget(label(title, "h2"))
        if description:
            layout.addWidget(label(description, "muted", wrap=True))
        return frame, layout

    def _grid(self) -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(11)
        grid.setColumnMinimumWidth(0, 150)
        grid.setColumnStretch(1, 1)
        return grid

    def _add_row(self, grid: QGridLayout, row: int, title: str, widget: QWidget, hint: str = "") -> None:
        grid.addWidget(label(title, "field_label"), row, 0, Qt.AlignmentFlag.AlignTop)
        holder = QVBoxLayout()
        holder.setSpacing(3)
        holder.setContentsMargins(0, 0, 0, 0)
        holder.addWidget(widget)
        if hint:
            holder.addWidget(label(hint, "faint", wrap=True))
        grid.addLayout(holder, row, 1)

    def _scroll_tab(self, inner: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        holder.setObjectName("PageScrollContent")
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 12, 6, 16)
        layout.setSpacing(14)
        layout.addWidget(inner)
        scroll.setWidget(holder)
        return scroll

    def _combo(self, items) -> QComboBox:
        combo = QComboBox()
        for value, text in items:
            combo.addItem(text, value)
        return combo

    # ======================================================================= build
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 16)
        outer.setSpacing(12)
        outer.addWidget(PageHeader(
            "Settings",
            "Configure folders, concurrency, engines, and application diagnostics. Changes are saved immediately.",
            self._theme,
        ))
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        outer.addWidget(self.tabs, 1)
        self.tabs.addTab(self._scroll_tab(self._build_general_tab()), "General")
        self.tabs.addTab(self._scroll_tab(self._build_downloads_tab()), "Downloads")
        self.tabs.addTab(self._scroll_tab(self._build_dependencies_tab()), "Dependencies")
        self.tabs.addTab(self._scroll_tab(self._build_diagnostics_tab()), "Diagnostics")
        self.tabs.addTab(self._scroll_tab(self._build_about_tab()), "About")
        self.tabs.currentChanged.connect(self._on_tab_changed)

    # ------------------------------------------------------------------ General
    def _build_general_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        appearance, al = self._make_card("Appearance & startup")
        grid = self._grid()
        self.theme_combo = self._combo((("dark", "Dark"), ("light", "Light"), ("system", "Follow system")))
        self.theme_combo.currentIndexChanged.connect(lambda _i: self._commit_combo("ui.theme", self.theme_combo))
        self._add_row(grid, 0, "Theme", self.theme_combo, "Dark is the default. The theme switches instantly across every page.")
        self.startup_combo = self._combo(_STARTUP_CHOICES)
        self.startup_combo.currentIndexChanged.connect(lambda _i: self._commit_combo("ui.startup_behavior", self.startup_combo))
        self._add_row(grid, 1, "Page at startup", self.startup_combo, "Choose “Last opened page” to return to where you left off.")
        self.notifications_check = QCheckBox("Show toast notifications")
        self.notifications_check.setToolTip("Display in-app notifications for finished downloads, errors, and engine changes.")
        self.notifications_check.toggled.connect(lambda checked: self._commit("ui.notifications", bool(checked)))
        self._add_row(grid, 2, "Notifications", self.notifications_check, "Completion, failure, and engine messages appear as toasts in the top-right corner.")
        language_holder = QWidget()
        lh = QHBoxLayout(language_holder)
        lh.setContentsMargins(0, 0, 0, 0)
        lh.setSpacing(8)
        lh.addWidget(label("English", "h3"))
        lh.addWidget(Badge("English only", "muted"))
        lh.addStretch(1)
        self._add_row(grid, 3, "Language", language_holder, "This build ships with an English interface. Translations need a catalogue that is not included; nothing is machine-translated at runtime.")
        al.addLayout(grid)
        layout.addWidget(appearance)

        logging_card, ll = self._make_card("Logging", "Application logs are JSON lines with rotating files. Credentials, cookies, and tokens are redacted before writing.")
        lgrid = self._grid()
        self.log_level_combo = self._combo((("DEBUG", "Debug — verbose"), ("INFO", "Info — default"), ("WARNING", "Warning"), ("ERROR", "Error")))
        self.log_level_combo.currentIndexChanged.connect(lambda _i: self._commit_combo("logging.level", self.log_level_combo))
        self._add_row(lgrid, 0, "Log level", self.log_level_combo, "Debug logs include more engine detail; secrets stay masked.")
        self.capture_output_check = QCheckBox("Record yt-dlp informational output in the application log")
        self.capture_output_check.toggled.connect(lambda checked: self._commit("logging.capture_engine_output", bool(checked)))
        self._add_row(lgrid, 1, "Engine output", self.capture_output_check, "Warnings, errors, and post-processor lines are always shown in task logs and never contain credentials.")
        self.log_path_label = label("", "faint", wrap=True)
        self.log_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._add_row(lgrid, 2, "Log file", self.log_path_label)
        ll.addLayout(lgrid)
        layout.addWidget(logging_card)
        layout.addStretch(1)
        return page

    # ---------------------------------------------------------------- Downloads
    def _build_downloads_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        storage, sl = self._make_card("Folders", "Used whenever a task leaves its own output folder blank.")
        sgrid = self._grid()
        self.download_dir_edit = QLineEdit()
        self.download_dir_edit.setProperty("mono", "true")
        self.download_dir_edit.editingFinished.connect(self._commit_download_dir)
        browse_dir = IconButton("Browse", "folder", self._theme, color_key="text", variant="secondary", size=14)
        browse_dir.clicked.connect(self._browse_download_dir)
        open_dir = IconButton("Open", "external", self._theme, color_key="text", variant="ghost", size=14)
        open_dir.clicked.connect(self._open_download_dir)
        dir_holder = QWidget()
        dh = QHBoxLayout(dir_holder)
        dh.setContentsMargins(0, 0, 0, 0)
        dh.setSpacing(6)
        dh.addWidget(self.download_dir_edit, 1)
        dh.addWidget(browse_dir)
        dh.addWidget(open_dir)
        self._add_row(sgrid, 0, "Download folder", dir_holder, "Existing files are never deleted or overwritten silently by this app; yt-dlp handles name collisions per its own rules.")
        self.temp_dir_edit = QLineEdit()
        self.temp_dir_edit.setProperty("mono", "true")
        self.temp_dir_edit.setPlaceholderText("Optional — defaults to yt-dlp's own temporary folder")
        self.temp_dir_edit.editingFinished.connect(self._commit_temp_dir)
        browse_temp = IconButton("Browse", "folder", self._theme, color_key="text", variant="secondary", size=14)
        browse_temp.clicked.connect(self._browse_temp_dir)
        self._add_row(sgrid, 1, "Temporary folder", self._temp_holder(browse_temp), "Passed as --paths temp:<folder> for intermediate .part files during merges and conversions.")
        self.ask = QCheckBox("Ask where to save each download")
        self.ask.toggled.connect(lambda value: self._commit("download.ask", value))
        self._add_row(sgrid, 2, "Quick download", self.ask)
        self.kind = self._combo([("Video","Video"),("Audio","Audio")])
        self.quality = self._combo([(v,v) for v in ("Best available","2160p","1440p","1080p","720p","480p")])
        self.kind.currentIndexChanged.connect(lambda _: self._commit_combo("download.kind", self.kind))
        self.quality.currentIndexChanged.connect(lambda _: self._commit_combo("download.quality", self.quality))
        self._add_row(sgrid, 3, "Default media", self.kind)
        self._add_row(sgrid, 4, "Preferred resolution", self.quality)
        sl.addLayout(sgrid)
        layout.addWidget(storage)

        behavior, bl = self._make_card("Queue & defaults")
        bgrid = self._grid()
        self.concurrent_spin = QSpinBox()
        self.concurrent_spin.setRange(1, 10)
        self.concurrent_spin.valueChanged.connect(lambda value: self._commit("download.max_concurrent", int(value)))
        self._add_row(bgrid, 0, "Concurrent downloads", self.concurrent_spin, "1–10 downloads may run at the same time. Queued tasks start automatically as slots free up.")
        self.default_format_edit = QLineEdit()
        self.default_format_edit.setProperty("mono", "true")
        self.default_format_edit.setPlaceholderText("bv*+ba/b")
        self.default_format_edit.editingFinished.connect(lambda: self._commit_text("download.default_format", self.default_format_edit))
        self._add_row(bgrid, 1, "Default format selector", self.default_format_edit, "yt-dlp -f expression used when no inspected format is selected. Examples: bv*+ba/b, ba/b, b[height<=?1080].")
        self.template_edit = QLineEdit()
        self.template_edit.setProperty("mono", "true")
        self.template_edit.setPlaceholderText("%(title)s [%(id)s].%(ext)s")
        self.template_edit.editingFinished.connect(lambda: self._commit_text("download.output_template", self.template_edit, require_non_empty=True))
        self._add_row(bgrid, 2, "Output template", self.template_edit, "yt-dlp -o template. Fields: %(title)s, %(id)s, %(ext)s, %(uploader)s, %(upload_date)s, %(resolution)s, %(playlist_index)s.")
        self.auto_retry_check = QCheckBox("Automatically retry failed downloads")
        self.auto_retry_check.toggled.connect(lambda checked: self._commit("download.auto_retry", bool(checked)))
        self._add_row(bgrid, 3, "Automatic retries", self.auto_retry_check, "Retries use exponential backoff when yt-dlp exits with a retryable network or extractor error.")
        self.max_retries_spin = QSpinBox()
        self.max_retries_spin.setRange(0, 20)
        self.max_retries_spin.valueChanged.connect(lambda value: self._commit("download.max_retries", int(value)))
        self._add_row(bgrid, 4, "Maximum retries", self.max_retries_spin, "0 disables automatic retries. Applies to newly started attempts.")
        self.ignore_config_check = QCheckBox("Pass --ignore-config to yt-dlp")
        self.ignore_config_check.setToolTip("Skip yt-dlp's own configuration files so downloads follow exactly the options shown in this app.")
        self.ignore_config_check.toggled.connect(lambda checked: self._commit("engine.ignore_config", bool(checked)))
        self._add_row(bgrid, 5, "yt-dlp configuration", self.ignore_config_check, "Recommended on. Turn off only if you intentionally maintain ~/.config/yt-dlp/config and want it merged into every run.")
        bl.addLayout(bgrid)
        layout.addWidget(behavior)

        audio, aul = self._make_card("Audio & subtitles defaults")
        agrid = self._grid()
        self.audio_format_combo = self._combo([(fmt, fmt.upper() if fmt != "best" else "Keep original (no conversion)") for fmt in SUPPORTED_AUDIO_FORMATS])
        self.audio_format_combo.currentIndexChanged.connect(lambda _i: self._commit_combo("download.audio_format", self.audio_format_combo))
        self._add_row(agrid, 0, "Audio format", self.audio_format_combo, "Default target for audio-only downloads. “Keep original” copies the source audio stream without conversion.")
        self.audio_quality_combo = self._combo(_QUALITY_CHOICES)
        self.audio_quality_combo.currentIndexChanged.connect(lambda _i: self._commit_combo("download.audio_quality", self.audio_quality_combo))
        self._add_row(agrid, 1, "Audio quality", self.audio_quality_combo, "0 is best (largest file), 10 is worst. VBR applies to mp3/vorbis/opus; CBR bitrate is used for aac/alac.")
        self.subtitle_langs_edit = QLineEdit()
        self.subtitle_langs_edit.setProperty("mono", "true")
        self.subtitle_langs_edit.setPlaceholderText("en,es,fr or en.*,all")
        self.subtitle_langs_edit.editingFinished.connect(lambda: self._commit_text("download.subtitle_languages", self.subtitle_langs_edit))
        self._add_row(agrid, 2, "Subtitle languages", self.subtitle_langs_edit, "Passed to --sub-langs when subtitles are enabled on a download.")
        aul.addLayout(agrid)
        layout.addWidget(audio)
        layout.addStretch(1)
        return page

    def _temp_holder(self, browse_button: IconButton) -> QWidget:
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(self.temp_dir_edit, 1)
        row.addWidget(browse_button)
        return holder

    # ------------------------------------------------------------- Dependencies
    def _build_dependencies_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        # yt-dlp card
        yt_card, yl = self._make_card("yt-dlp", "The download engine. Detection runs asynchronously and never blocks the interface.")
        yt_head = QHBoxLayout()
        yt_head.setSpacing(11)
        self.yt_status_tile = IconTile("terminal", self._theme, color_key="accent", tile_key="accent_soft", size=38, icon_size=18)
        yt_head.addWidget(self.yt_status_tile)
        yt_text = QVBoxLayout()
        yt_text.setSpacing(1)
        self.yt_title = label("Checking yt-dlp…", "h3")
        self.yt_detail = label("", "faint", wrap=True)
        self.yt_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        yt_text.addWidget(self.yt_title)
        yt_text.addWidget(self.yt_detail)
        yt_head.addLayout(yt_text, 1)
        self.yt_badge = Badge("Checking", "muted")
        yt_head.addWidget(self.yt_badge, 0, Qt.AlignmentFlag.AlignTop)
        yl.addLayout(yt_head)
        yl.addWidget(hline())

        path_row = QHBoxLayout()
        path_row.setSpacing(6)
        self.yt_path_edit = QLineEdit()
        self.yt_path_edit.setProperty("mono", "true")
        self.yt_path_edit.setPlaceholderText("Automatic — bundled, then PATH, then common install locations")
        self.yt_path_edit.editingFinished.connect(self._commit_ytdlp_path)
        path_row.addWidget(self.yt_path_edit, 1)
        yt_browse = IconButton("Browse…", "folder", self._theme, color_key="text", variant="secondary", size=14)
        yt_browse.clicked.connect(self._browse_ytdlp)
        path_row.addWidget(yt_browse)
        self.yt_clear_button = IconButton("Use automatic", "rotate", self._theme, color_key="text_muted", variant="ghost", size=14)
        self.yt_clear_button.clicked.connect(self._clear_ytdlp_path)
        path_row.addWidget(self.yt_clear_button)
        yl.addLayout(path_row)
        yl.addWidget(label("Executable path. Leave empty to auto-detect a bundled binary, PATH, or standard install locations (including pip and Homebrew).", "faint", wrap=True))

        update_row = QHBoxLayout()
        update_row.setSpacing(8)
        self.yt_check_update_button = IconButton("Check for updates", "refresh", self._theme, color_key="text", variant="secondary", size=14)
        self.yt_check_update_button.clicked.connect(self._check_ytdlp_update)
        self.yt_update_button = IconButton("Update yt-dlp now", "download", self._theme, color_key="on_accent", variant="primary", size=14)
        self.yt_update_button.clicked.connect(self._update_ytdlp)
        update_row.addWidget(self.yt_check_update_button)
        update_row.addWidget(self.yt_update_button)
        update_row.addStretch(1)
        yl.addLayout(update_row)
        self.yt_update_status = label("Update checks query the official yt-dlp GitHub releases and never download anything until you press Update.", "faint", wrap=True)
        yl.addWidget(self.yt_update_status)
        yl.addWidget(label("Updating runs the official “yt-dlp -U” self-update, which only works for self-updating builds (standalone binaries or pip installs with write access).", "faint", wrap=True))
        layout.addWidget(yt_card)

        # FFmpeg card
        ff_card, fl = self._make_card("FFmpeg (optional)", "Required for merging separate video and audio streams, audio conversion, embedding thumbnails/metadata/subtitles, and SponsorBlock removal.")
        ff_head = QHBoxLayout()
        ff_head.setSpacing(11)
        self.ff_status_tile = IconTile("film", self._theme, color_key="accent", tile_key="accent_soft", size=38, icon_size=18)
        ff_head.addWidget(self.ff_status_tile)
        ff_text = QVBoxLayout()
        ff_text.setSpacing(1)
        self.ff_title = label("Checking FFmpeg…", "h3")
        self.ff_detail = label("", "faint", wrap=True)
        self.ff_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ff_text.addWidget(self.ff_title)
        ff_text.addWidget(self.ff_detail)
        ff_head.addLayout(ff_text, 1)
        self.ff_badge = Badge("Checking", "muted")
        ff_head.addWidget(self.ff_badge, 0, Qt.AlignmentFlag.AlignTop)
        fl.addLayout(ff_head)
        fl.addWidget(hline())
        ff_path_row = QHBoxLayout()
        ff_path_row.setSpacing(6)
        self.ff_path_edit = QLineEdit()
        self.ff_path_edit.setProperty("mono", "true")
        self.ff_path_edit.setPlaceholderText("Automatic — bundled or PATH (ffmpeg)")
        self.ff_path_edit.editingFinished.connect(self._commit_ffmpeg_path)
        ff_path_row.addWidget(self.ff_path_edit, 1)
        ff_browse = IconButton("Browse…", "folder", self._theme, color_key="text", variant="secondary", size=14)
        ff_browse.clicked.connect(self._browse_ffmpeg)
        ff_path_row.addWidget(ff_browse)
        fl.addLayout(ff_path_row)
        fl.addWidget(label("FFmpeg executable path. yt-dlp is given this location via --ffmpeg-location. FFprobe is looked up next to it automatically.", "faint", wrap=True))
        ff_probe_row = QHBoxLayout()
        ff_probe_row.setSpacing(6)
        self.ffprobe_path_edit = QLineEdit()
        self.ffprobe_path_edit.setProperty("mono", "true")
        self.ffprobe_path_edit.setPlaceholderText("Automatic — next to FFmpeg or PATH (ffprobe)")
        self.ffprobe_path_edit.editingFinished.connect(self._commit_ffprobe_path)
        ff_probe_row.addWidget(self.ffprobe_path_edit, 1)
        ffprobe_browse = IconButton("Browse…", "folder", self._theme, color_key="text", variant="secondary", size=14)
        ffprobe_browse.clicked.connect(self._browse_ffprobe)
        ff_probe_row.addWidget(ffprobe_browse)
        fl.addLayout(ff_probe_row)
        self.ff_clear_button = IconButton("Use automatic paths", "rotate", self._theme, color_key="text_muted", variant="ghost", size=14)
        self.ff_clear_button.clicked.connect(self._clear_ffmpeg_paths)
        fl.addWidget(self.ff_clear_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.ff_encoders_label = label("", "faint", wrap=True)
        fl.addWidget(self.ff_encoders_label)
        self.ff_support_row = QHBoxLayout()
        self.ff_support_row.setSpacing(6)
        fl.addLayout(self.ff_support_row)
        layout.addWidget(ff_card)
        layout.addStretch(1)
        return page

    # --------------------------------------------------------------- Diagnostics
    def _build_diagnostics_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        ctx, cl = self._make_card("Environment", "Everything below is read live from this installation. Copy diagnostics when reporting an issue.")
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(7)
        grid.setColumnMinimumWidth(0, 150)
        grid.setColumnStretch(1, 1)
        keys = (
            ("application", "Application"), ("python", "Python"), ("qt", "Qt"), ("platform", "Platform"),
            ("data_dir", "Data folder"), ("cache_dir", "Cache folder"), ("database", "Database"),
            ("log_file", "Log file"), ("ytdlp", "yt-dlp"), ("ytdlp_options", "CLI options indexed"),
            ("ffmpeg", "FFmpeg"), ("ffprobe", "FFprobe"), ("stats", "Downloads"),
        )
        for row, (key, title) in enumerate(keys):
            grid.addWidget(label(title, "field_label"), row, 0, Qt.AlignmentFlag.AlignTop)
            value = label("—", "muted", wrap=True)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(value, row, 1)
            self._diagnostics_labels[key] = value
        cl.addLayout(grid)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        copy_button = IconButton("Copy diagnostics", "copy", self._theme, color_key="text", variant="secondary", size=14)
        copy_button.clicked.connect(self._copy_diagnostics)
        open_logs = IconButton("Open log folder", "external", self._theme, color_key="text", variant="secondary", size=14)
        open_logs.clicked.connect(lambda: self._open_path(self._app.paths.log_dir, "log folder"))
        open_data = IconButton("Open data folder", "folder", self._theme, color_key="text", variant="secondary", size=14)
        open_data.clicked.connect(lambda: self._open_path(self._app.paths.data_dir, "data folder"))
        actions.addWidget(copy_button)
        actions.addWidget(open_logs)
        actions.addWidget(open_data)
        actions.addStretch(1)
        cl.addLayout(actions)
        layout.addWidget(ctx)

        maint, ml = self._make_card("Maintenance", "These actions only touch data owned by YTDL Studio.")
        self.cache_label = label("", "muted", wrap=True)
        ml.addWidget(self.cache_label)
        row = QHBoxLayout()
        row.setSpacing(8)
        clear_cache = IconButton("Clear thumbnail cache", "trash", self._theme, color_key="text", variant="secondary", size=14)
        clear_cache.clicked.connect(self._clear_thumbnail_cache)
        reset_button = IconButton("Reset all settings…", "rotate", self._theme, color_key="danger", variant="danger", size=14)
        reset_button.clicked.connect(self._reset_settings)
        row.addWidget(clear_cache)
        row.addWidget(reset_button)
        row.addStretch(1)
        ml.addLayout(row)
        ml.addWidget(label("Resetting restores folder, concurrency, theme, engine, and advanced options to their defaults. Session-only secrets are cleared, download history and files are untouched, and the last opened page is preserved.", "faint", wrap=True))
        layout.addWidget(maint)
        layout.addStretch(1)
        return page

    # --------------------------------------------------------------------- About
    def _build_about_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(14)

        about, al = self._make_card("")
        al.setSpacing(10)
        brand = QHBoxLayout()
        brand.setSpacing(14)
        brand.addWidget(IconTile("download", self._theme, color_key="on_accent", tile_key="accent", size=64, icon_size=30, radius=18))
        brand_text = QVBoxLayout()
        brand_text.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.addWidget(label(APP_NAME, "h1"))
        title_row.addWidget(Badge(f"v{APP_VERSION}", "accent"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        brand_text.addLayout(title_row)
        brand_text.addWidget(label(APP_DESCRIPTION, "muted"))
        brand.addLayout(brand_text, 1)
        al.addLayout(brand)
        al.addWidget(hline())
        al.addWidget(label(
            "YTDL Studio is a native desktop front-end for yt-dlp. It builds real yt-dlp commands, runs every download as an isolated process, "
            "shows machine-readable progress, keeps a persistent queue and history, and exposes the full yt-dlp option set through structured editors and the CLI Console.",
            "muted", wrap=True,
        ))
        al.addWidget(label(
            "yt-dlp is a separate open-source project and is not bundled with this installer by default; YTDL Studio detects a bundled copy when present and otherwise uses the yt-dlp executable you install or select. "
            "FFmpeg is optional and used only for merging, conversion, embedding, and SponsorBlock features. Neither project is affiliated with YTDL Studio.",
            "faint", wrap=True,
        ))
        layout.addWidget(about)

        stack, sl = self._make_card("Built with")
        for line in (
            "Python 3.13+ · PySide6 (Qt 6) · SQLAlchemy 2 · SQLite (WAL)",
            "Process control: Qt QProcess with argv lists only — never a shell",
            "Packaging: PyInstaller standalone builds, native GitHub Actions runners",
        ):
            sl.addWidget(label("•  " + line, "muted", wrap=True))
        layout.addWidget(stack)

        links, ll = self._make_card("Links & license")
        ll.addWidget(label("Released under the MIT License. yt-dlp is Unlicense-based; FFmpeg licensing depends on the build you install.", "muted", wrap=True))
        row = QHBoxLayout()
        row.setSpacing(8)
        for text, icon_name, url in (
            ("yt-dlp on GitHub", "external", "https://github.com/yt-dlp/yt-dlp"),
            ("Project", "external", APP_URL),
            ("FFmpeg", "external", "https://ffmpeg.org/"),
        ):
            button = IconButton(text, icon_name, self._theme, color_key="text", variant="secondary", size=14)
            button.clicked.connect(lambda _c=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            row.addWidget(button)
        row.addStretch(1)
        ll.addLayout(row)
        layout.addWidget(links)
        layout.addStretch(1)
        return page

    # ==================================================================== signals
    def _connect(self) -> None:
        self._app.ytdlp.changed.connect(self._refresh_dependencies)
        self._app.ffmpeg.changed.connect(self._refresh_dependencies)
        self._app.updates.ytdlp_update_available.connect(self._on_update_available)
        self._app.updates.check_finished.connect(self._on_update_check_finished)
        self._app.ytdlp.update_finished.connect(self._on_update_finished)
        self._app.ytdlp.update_output.connect(self._on_update_output)
        self._app.events.engine_changed.connect(self._refresh_diagnostics)
        self._app.events.download_removed.connect(lambda _id: self._schedule_diagnostics())
        self._app.events.stats_changed.connect(self._schedule_diagnostics)
        self._diag_timer = QTimer(self)
        self._diag_timer.setSingleShot(True)
        self._diag_timer.setInterval(400)
        self._diag_timer.timeout.connect(self._refresh_diagnostics)

    def _schedule_diagnostics(self, *_args) -> None:
        if self.tabs.currentIndex() == 3 and self.isVisible():
            self._diag_timer.start()

    def _on_tab_changed(self, index: int) -> None:
        if index == 2:
            self._refresh_dependencies()
            self._load_dependencies_fields()
        elif index == 3:
            self._refresh_diagnostics()

    def on_show(self) -> None:
        self._load_all()
        if self.tabs.currentIndex() in {2, 3}:
            self._refresh_dependencies()
            self._refresh_diagnostics()

    def show_dependencies(self) -> None:
        """Open the Dependencies tab (used by engine-status shortcuts)."""

        self.tabs.setCurrentIndex(2)
        self._load_dependencies_fields()
        self._refresh_dependencies()

    # ================================================================= load / save
    def _load_all(self) -> None:
        self._loading = True
        try:
            self._load_general()
            self._load_downloads()
            self._load_dependencies_fields()
        finally:
            self._loading = False
        self._refresh_dependencies()

    def _set_combo(self, combo: QComboBox, value: str) -> None:
        index = combo.findData(value)
        combo.setCurrentIndex(max(index, 0))

    def _load_general(self) -> None:
        settings = self._app.settings
        self._set_combo(self.theme_combo, settings.get_str("ui.theme", "dark"))
        self._set_combo(self.startup_combo, settings.get_str("ui.startup_behavior", "dashboard"))
        self.notifications_check.setChecked(settings.get_bool("ui.notifications", True))
        self._set_combo(self.log_level_combo, settings.get_str("logging.level", "INFO"))
        self.capture_output_check.setChecked(settings.get_bool("logging.capture_engine_output", True))
        from ytdl_studio.utils.logging_setup import get_log_path

        log_path = get_log_path()
        self.log_path_label.setText(str(log_path) if log_path else "Not configured")

    def _load_downloads(self) -> None:
        settings = self._app.settings
        self.ask.setChecked(settings.get_bool("download.ask"))
        self._set_combo(self.kind,settings.get_str("download.kind"))
        self._set_combo(self.quality,settings.get_str("download.quality"))
        self.download_dir_edit.setText(settings.get_str("download.directory"))
        self.temp_dir_edit.setText(settings.get_str("download.temp_directory"))
        self.concurrent_spin.setValue(settings.get_int("download.max_concurrent", 3))
        self.default_format_edit.setText(settings.get_str("download.default_format"))
        self.template_edit.setText(settings.get_str("download.output_template"))
        self.auto_retry_check.setChecked(settings.get_bool("download.auto_retry", True))
        self.max_retries_spin.setValue(settings.get_int("download.max_retries", 3))
        self.ignore_config_check.setChecked(settings.get_bool("engine.ignore_config", True))
        self._set_combo(self.audio_format_combo, settings.get_str("download.audio_format", "mp3"))
        self._set_combo(self.audio_quality_combo, settings.get_str("download.audio_quality", "0"))
        self.subtitle_langs_edit.setText(settings.get_str("download.subtitle_languages", "en"))

    def _load_dependencies_fields(self) -> None:
        self._loading = True
        try:
            settings = self._app.settings
            self.yt_path_edit.setText(settings.get_str("engine.ytdlp_path"))
            self.ff_path_edit.setText(settings.get_str("engine.ffmpeg_path"))
            self.ffprobe_path_edit.setText(settings.get_str("engine.ffprobe_path"))
        finally:
            self._loading = False

    def _commit(self, key: str, value: object) -> bool:
        if self._loading:
            return False
        try:
            self._app.settings.set(key, value)
            return True
        except ValidationError as exc:
            self._app.events.notification.emit("warning", "Setting not saved", exc.message)
            self._load_all()
            return False

    def _commit_combo(self, key: str, combo: QComboBox) -> None:
        if self._loading:
            return
        self._commit(key, str(combo.currentData() or ""))

    def _commit_text(self, key: str, edit: QLineEdit, *, require_non_empty: bool = False) -> None:
        if self._loading:
            return
        text = edit.text().strip()
        if require_non_empty and not text:
            self._app.events.notification.emit("warning", "Setting not saved", "This field cannot be empty. The previous value was restored.")
            edit.setText(self._app.settings.get_str(key))
            return
        if not self._commit(key, text):
            edit.setText(self._app.settings.get_str(key))

    # ------------------------------------------------------------- folder actions
    def _commit_download_dir(self) -> None:
        if self._loading:
            return
        raw = self.download_dir_edit.text().strip()
        if not raw:
            self._app.events.notification.emit("warning", "Folder not saved", "Choose a download folder; the previous one was kept.")
            self.download_dir_edit.setText(self._app.settings.get_str("download.directory"))
            return
        path = Path(raw).expanduser()
        try:
            path.mkdir(parents=True, exist_ok=True)
            if not path.is_dir():
                raise OSError("not a folder")
            probe = path / ".ytdl-studio-write-test"
            probe.write_bytes(b"")
            probe.unlink()
        except OSError as exc:
            self._app.events.notification.emit("warning", "Folder not usable", f"{path}: {exc}. The previous folder was kept.")
            self.download_dir_edit.setText(self._app.settings.get_str("download.directory"))
            return
        if self._commit("download.directory", str(path)):
            self.download_dir_edit.setText(str(path))

    def _commit_temp_dir(self) -> None:
        if self._loading:
            return
        raw = self.temp_dir_edit.text().strip()
        if raw:
            path = Path(raw).expanduser()
            try:
                path.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                self._app.events.notification.emit("warning", "Temporary folder not usable", f"{path}: {exc}")
                self.temp_dir_edit.setText(self._app.settings.get_str("download.temp_directory"))
                return
            raw = str(path)
        self._commit("download.temp_directory", raw)

    def _browse_download_dir(self) -> None:
        start = self.download_dir_edit.text().strip() or self._app.settings.get_str("download.directory")
        chosen = QFileDialog.getExistingDirectory(self, "Choose download folder", start)
        if chosen:
            self.download_dir_edit.setText(chosen)
            self._commit_download_dir()

    def _browse_temp_dir(self) -> None:
        start = self.temp_dir_edit.text().strip() or self._app.settings.get_str("download.directory")
        chosen = QFileDialog.getExistingDirectory(self, "Choose temporary folder", start)
        if chosen:
            self.temp_dir_edit.setText(chosen)
            self._commit_temp_dir()

    def _open_download_dir(self) -> None:
        folder = Path(self._app.settings.get_str("download.directory")).expanduser()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._app.events.notification.emit("warning", "Folder unavailable", str(exc))
            return
        ok, message = open_local_path(folder)
        if not ok:
            self._app.events.notification.emit("warning", "Could not open folder", message)

    # --------------------------------------------------------------- dependencies
    def _browse_ytdlp(self) -> None:
        start = self.yt_path_edit.text().strip() or str(Path.home())
        chosen, _filter = QFileDialog.getOpenFileName(self, "Select yt-dlp executable", start, "All files (*)")
        if chosen:
            self.yt_path_edit.setText(chosen)
            self._commit_ytdlp_path()

    def _commit_ytdlp_path(self) -> None:
        if self._loading:
            return
        text = self.yt_path_edit.text().strip()
        if text and not Path(text).expanduser().exists():
            self._app.events.notification.emit("warning", "yt-dlp not found", f"{text} does not exist. Detection will report what is available.")
        self._commit("engine.ytdlp_path", text)

    def _clear_ytdlp_path(self) -> None:
        self.yt_path_edit.clear()
        self._commit("engine.ytdlp_path", "")

    def _browse_ffmpeg(self) -> None:
        start = self.ff_path_edit.text().strip() or str(Path.home())
        chosen, _filter = QFileDialog.getOpenFileName(self, "Select FFmpeg executable", start, "All files (*)")
        if chosen:
            self.ff_path_edit.setText(chosen)
            self._commit_ffmpeg_path()

    def _commit_ffmpeg_path(self) -> None:
        if self._loading:
            return
        self._commit("engine.ffmpeg_path", self.ff_path_edit.text().strip())

    def _browse_ffprobe(self) -> None:
        start = self.ffprobe_path_edit.text().strip() or str(Path.home())
        chosen, _filter = QFileDialog.getOpenFileName(self, "Select FFprobe executable", start, "All files (*)")
        if chosen:
            self.ffprobe_path_edit.setText(chosen)
            self._commit_ffprobe_path()

    def _commit_ffprobe_path(self) -> None:
        if self._loading:
            return
        self._commit("engine.ffprobe_path", self.ffprobe_path_edit.text().strip())

    def _clear_ffmpeg_paths(self) -> None:
        self.ff_path_edit.clear()
        self.ffprobe_path_edit.clear()
        try:
            self._app.settings.set_many({"engine.ffmpeg_path": "", "engine.ffprobe_path": ""})
        except ValidationError as exc:
            self._app.events.notification.emit("warning", "Setting not saved", exc.message)

    def _refresh_dependencies(self) -> None:
        info = self._app.ytdlp.info
        probing = self._app.ytdlp.is_probing
        if probing:
            self.yt_title.setText("Detecting yt-dlp…")
            self.yt_detail.setText("Running yt-dlp --version and reading --help")
            self.yt_badge.set_state("Checking", "muted")
            self.yt_status_tile.set_icon("refresh", "accent")
        elif info.available:
            self.yt_title.setText(f"yt-dlp {info.version}")
            catalog = info.help_catalog
            help_text = f"{len(catalog.options)} CLI options indexed from --help" if catalog.loaded else "help catalogue unavailable"
            self.yt_detail.setText(f"{info.path}  ·  {info.source_label}  ·  {help_text}")
            self.yt_badge.set_state("Ready", "success")
            self.yt_status_tile.set_icon("terminal", "accent")
        else:
            self.yt_title.setText("yt-dlp not found")
            self.yt_detail.setText(info.error or "Install yt-dlp or choose its executable path below.")
            self.yt_badge.set_state("Missing", "danger")
            self.yt_status_tile.set_icon("terminal", "danger")
        self.yt_clear_button.setEnabled(bool(self._app.settings.get_str("engine.ytdlp_path")))

        latest = self._app.updates.latest_version
        update_available = bool(info.available and info.version and latest and is_newer_version(latest, info.version))
        updating = self._app.ytdlp.update_process() is not None
        self.yt_update_button.setEnabled(bool(info.available and not updating))
        self.yt_update_button.setToolTip(
            "Run yt-dlp -U to install the latest official release." if info.available
            else "yt-dlp must be detected before it can be updated."
        )
        if updating:
            self.yt_update_button.setText("Updating…")
        else:
            self.yt_update_button.setText("Update yt-dlp now")
        if update_available and not updating:
            self.yt_update_status.setText(f"Update available: yt-dlp {latest} (installed: {info.version}). Press “Update yt-dlp now” to install it.")
        self._update_check_buttons()

        ff = self._app.ffmpeg.info
        if self._app.ffmpeg.is_probing:
            self.ff_title.setText("Detecting FFmpeg…")
            self.ff_detail.setText("Probing ffmpeg, ffprobe, and available audio encoders")
            self.ff_badge.set_state("Checking", "muted")
            self.ff_status_tile.set_icon("refresh", "accent")
        elif ff.available:
            self.ff_title.setText(ff.status_label)
            self.ff_detail.setText(ff.detail_label)
            self.ff_badge.set_state("Ready" if ff.ffprobe_available else "Partial", "success" if ff.ffprobe_available else "warning")
            self.ff_status_tile.set_icon("film", "accent")
        else:
            self.ff_title.setText("FFmpeg not detected")
            self.ff_detail.setText(ff.error or "Optional. Single-file downloads still work; merging and conversion need FFmpeg.")
            self.ff_badge.set_state("Optional", "warning")
            self.ff_status_tile.set_icon("film", "warning")
        self.ff_clear_button.setEnabled(bool(self._app.settings.get_str("engine.ffmpeg_path") or self._app.settings.get_str("engine.ffprobe_path")))
        self.ff_encoders_label.setText(
            f"{len(ff.audio_encoders)} audio encoder(s) detected. Format support below reflects what this FFmpeg build can actually encode."
            if ff.available else "Audio encoder support is checked once FFmpeg is detected."
        )
        while self.ff_support_row.count():
            item = self.ff_support_row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if ff.available:
            for fmt, supported in ff.support_map().items():
                if fmt == "best":
                    continue
                name = fmt.upper()
                tone = "success" if supported else "muted"
                badge = Badge(f"{name} {'✓' if supported else '—'}", tone)
                badge.setToolTip(
                    f"{name}: an encoder was found in this FFmpeg build." if supported
                    else f"{name}: no matching encoder was reported by this FFmpeg build."
                )
                self.ff_support_row.addWidget(badge)
            self.ff_support_row.addStretch(1)

    # -------------------------------------------------------------------- updates
    def _update_check_buttons(self) -> None:
        info = self._app.ytdlp.info
        self.yt_check_update_button.setEnabled(bool(info.available and not getattr(self, "_checking_update", False)))
        self.yt_check_update_button.setText("Checking…" if getattr(self, "_checking_update", False) else "Check for updates")

    def _check_ytdlp_update(self) -> None:
        info = self._app.ytdlp.info
        if not info.available or not info.version:
            self.yt_update_status.setText("yt-dlp must be detected before update checks can run.")
            return
        self._checking_update = True
        self._update_check_buttons()
        self.yt_update_status.setText("Checking the official yt-dlp GitHub releases…")
        self._app.updates.check_for_ytdlp_update(info.version)

    def _on_update_check_finished(self, success: bool, message: str) -> None:
        self._checking_update = False
        self._update_check_buttons()
        self.yt_update_status.setText(message)

    def _on_update_available(self, current: str, latest: str, url: str) -> None:
        info = self._app.ytdlp.info
        if info.available and info.version and is_newer_version(latest, info.version):
            self.yt_update_status.setText(f"Update available: yt-dlp {latest} (installed: {current}). Press “Update yt-dlp now” to install it.")
        else:
            self.yt_update_status.setText(f"yt-dlp is up to date ({current or info.version}). Latest release: {latest}.")
        self._refresh_dependencies()

    def _update_ytdlp(self) -> None:
        info = self._app.ytdlp.info
        if not info.available:
            return
        from ytdl_studio.ui.dialogs import confirm
        if not confirm(self, "Update yt-dlp?", "Run the configured executable’s self-update?", confirm_text="Update"):
            return
        self.yt_update_status.setText("Running yt-dlp self-update (-U). This can take a moment…")
        if not self._app.ytdlp.self_update():
            self.yt_update_status.setText("An update is already running, or yt-dlp is unavailable.")
        self._refresh_dependencies()

    def _on_update_output(self, line: str) -> None:
        text = (line or "").strip()
        if text:
            self.yt_update_status.setText(text[:280])

    def _on_update_finished(self, success: bool, message: str) -> None:
        if success:
            self.yt_update_status.setText("yt-dlp update finished. Version information is being refreshed.")
        else:
            self.yt_update_status.setText(message or "yt-dlp update failed. See the log for details.")
        self._refresh_dependencies()

    # ---------------------------------------------------------------- diagnostics
    def _refresh_diagnostics(self) -> None:
        diag = self._app.diagnostics()
        labels = self._diagnostics_labels
        labels["application"].setText(str(diag["application"]))
        labels["python"].setText(str(diag["python"]))
        labels["qt"].setText(str(diag["qt"]))
        labels["platform"].setText(str(diag["platform"]))
        labels["data_dir"].setText(str(diag["data_dir"]))
        labels["cache_dir"].setText(str(diag["cache_dir"]))
        labels["database"].setText(f"{diag['database']}  ({format_bytes(int(diag['database_bytes']))})")
        labels["log_file"].setText(str(diag["log_file"]) or "Not configured")
        if diag["ytdlp_version"]:
            labels["ytdlp"].setText(f"{diag['ytdlp_version']}  ·  {diag['ytdlp_path']}  ·  {diag['ytdlp_source']}")
        else:
            labels["ytdlp"].setText("Not detected")
        labels["ytdlp_options"].setText(
            f"{diag['ytdlp_help_options']} options in {diag['ytdlp_help_categories']} sections" if diag["ytdlp_help_options"] else "Catalogue unavailable"
        )
        labels["ffmpeg"].setText(
            f"{diag['ffmpeg_version'] or 'Detected'}  ·  {diag['ffmpeg_path'] or 'path unknown'}" if diag["ffmpeg_available"]
            else "Not detected (optional)"
        )
        labels["ffprobe"].setText(diag["ffprobe_version"] or ("Detected" if self._app.ffmpeg.info.ffprobe_available else "Not detected"))
        labels["stats"].setText(
            f"{diag['downloads_total']} total  ·  {diag['downloads_active']} active  ·  {diag['downloads_queued']} queued  ·  "
            f"{diag['downloads_completed']} completed  ·  {diag['downloads_failed']} failed"
        )
        count, size = self._thumbnail_cache_stats()
        self.cache_label.setText(
            f"Thumbnail cache: {count} file{'s' if count != 1 else ''}, {format_bytes(size)} in {self._app.paths.thumbnail_dir}"
        )

    def _thumbnail_cache_stats(self) -> tuple[int, int]:
        folder = self._app.paths.thumbnail_dir
        count = 0
        size = 0
        if folder.is_dir():
            for entry in folder.iterdir():
                try:
                    if entry.is_file():
                        count += 1
                        size += entry.stat().st_size
                except OSError:
                    continue
        return count, size

    def _copy_diagnostics(self) -> None:
        copy_to_clipboard(self._app.diagnostics_text())
        self._app.events.notification.emit("info", "Diagnostics copied", "Environment details were copied to the clipboard — no credentials are included.")

    def _open_path(self, path: Path, label_text: str) -> None:
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._app.events.notification.emit("warning", f"Could not open {label_text}", str(exc))
            return
        ok, message = open_local_path(path)
        if not ok:
            self._app.events.notification.emit("warning", f"Could not open {label_text}", message)

    def _clear_thumbnail_cache(self) -> None:
        from ytdl_studio.ui.dialogs import confirm

        count, size = self._thumbnail_cache_stats()
        if count == 0:
            self._app.events.notification.emit("info", "Thumbnail cache is empty", "There are no cached thumbnails to remove.")
            return
        if not confirm(
            self, "Clear thumbnail cache",
            f"Delete {count} cached thumbnail file(s) ({format_bytes(size)})? Thumbnails are downloaded again as needed.",
            confirm_text="Clear cache", destructive=True,
        ):
            return
        removed = 0
        for entry in self._app.paths.thumbnail_dir.iterdir():
            try:
                if entry.is_file():
                    entry.unlink()
                    removed += 1
            except OSError:
                continue
        self._refresh_diagnostics()
        self._app.events.notification.emit("success", "Thumbnail cache cleared", f"Removed {removed} cached file(s).")

    def _reset_settings(self) -> None:
        from ytdl_studio.ui.dialogs import confirm

        if not confirm(
            self, "Reset all settings",
            "Restore every setting to its default value? Session-only secrets are cleared. Download history, files, and the last opened page are kept.",
            confirm_text="Reset settings", destructive=True,
        ):
            return
        try:
            self._app.settings.reset()
        except ValidationError as exc:  # pragma: no cover - defensive
            self._app.events.notification.emit("warning", "Settings were not reset", exc.message)
            return
        self._load_all()
        self._refresh_diagnostics()
        self._app.events.notification.emit("success", "Settings reset", "All settings were restored to their defaults.")
