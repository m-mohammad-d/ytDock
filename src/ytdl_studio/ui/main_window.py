"""Main window: sidebar navigation, top bar, stacked pages, and toasts."""

from __future__ import annotations

import logging

from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QScrollArea,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.core.config import APP_NAME, APP_VERSION
from ytdl_studio.ui.components.common import (
    IconButton,
    IconTile,
    Toast,
)
from ytdl_studio.ui.dialogs import TaskDetailDialog
from ytdl_studio.ui.pages.active import ActivePage
from ytdl_studio.ui.pages.advanced_options import AdvancedOptionsPage
from ytdl_studio.ui.pages.cli_console import CliConsolePage
from ytdl_studio.ui.pages.dashboard import DashboardPage
from ytdl_studio.ui.pages.downloads import Downloads
from ytdl_studio.ui.pages.history import HistoryPage
from ytdl_studio.ui.pages.library import LibraryPage
from ytdl_studio.ui.pages.new_download import NewDownloadPage
from ytdl_studio.ui.pages.queue import QueuePage
from ytdl_studio.ui.pages.settings import SettingsPage
from ytdl_studio.ui.theme import ThemeManager
from ytdl_studio.utils.formatting import format_speed

logger = logging.getLogger(__name__)

NAV_SECTIONS = (
    (
        "Workspace",
        (
            ("dashboard", "Home", "download"),
            ("queue", "Downloads", "queue"),
            ("library", "Library", "library"),
            ("history", "History", "history"),
        ),
    ),
    (
        "Tools",
        (
            ("advanced", "Advanced", "sliders"),
            ("cli", "CLI Console", "terminal"),
        ),
    ),
)

SUBPAGES = {
    "dashboard": (("dashboard", "Quick download"), ("new_download", "Batch & formats")),
    "queue": (("queue", "Queued"), ("active", "Active"), ("completed", "Completed")),
    "history": (("history", "History"), ("overview", "Activity")),
}
PARENT = {key: parent for parent, items in SUBPAGES.items() for key, _ in items}

PAGE_META: dict[str, tuple[str, str]] = {
    "dashboard": ("Home", "Workspace"),
    "completed": ("Completed", "Library"),
    "new_download": ("New Download", "Workspace"),
    "queue": ("Download Queue", "Workspace"),
    "active": ("Active Downloads", "Workspace"),
    "overview": ("Activity", "Library"),
    "history": ("History", "Library"),
    "library": ("Media Library", "Library"),
    "advanced": ("Advanced Options", "Tools"),
    "cli": ("CLI Console", "Tools"),
    "settings": ("Settings", "Application"),
}

_SHORTCUT_ORDER = (
    "dashboard",
    "new_download",
    "queue",
    "active",
    "history",
    "library",
    "advanced",
    "cli",
    "settings",
)


class MainWindow(QMainWindow):
    """Application shell that hosts every page and wires cross-page navigation."""

    def __init__(
        self,
        app: ApplicationContext,
        theme: ThemeManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._app = app
        self._theme = theme
        self._current_key = ""
        self._nav_buttons: dict[str, IconButton] = {}
        self._nav_labels: dict[str, str] = {}
        self._detail_dialogs: dict[str, TaskDetailDialog] = {}

        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(800, 560)
        self._restore_geometry()

        self._build()
        self._build_shortcuts()
        self._connect()

        self.navigate(self._resolve_startup_page(), persist=False)
        self._refresh_engine_card()
        self._refresh_topbar()
        self._refresh_theme_button()

    # =================================================================== geometry
    def _restore_geometry(self) -> None:
        encoded = self._app.settings.get_str("ui.window_geometry", "")
        restored = False
        if encoded:
            try:
                restored = self.restoreGeometry(
                    QByteArray.fromBase64(encoded.encode("ascii"))
                )
            except Exception:  # noqa: BLE001 - corrupted geometry falls back to defaults
                restored = False
        if not restored:
            self.resize(1280, 720)
            screen = QGuiApplication.primaryScreen()
            if screen is not None:
                available = screen.availableGeometry()
                self.move(
                    available.x() + max(0, (available.width() - self.width()) // 2),
                    available.y() + max(0, (available.height() - self.height()) // 2),
                )

    def _save_geometry(self) -> None:
        try:
            encoded = bytes(self.saveGeometry().toBase64()).decode("ascii")
            self._app.settings.set("ui.window_geometry", encoded)
        except Exception:
            logger.exception("Could not persist window geometry")

    def closeEvent(self, event) -> None:
        self._save_geometry()
        # A queued refresh must not query a disposed profile after close.
        for timer in self.findChildren(QTimer):
            timer.stop()
        super().closeEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "collapse_items"):
            compact = self.width() < 1040
            self.sidebar.setFixedWidth(80 if compact else 206)
            for item in self.collapse_items:
                item.setVisible(not compact)
            for key, button in self._nav_buttons.items():
                title = self._nav_labels[key]
                button.setAccessibleName(title)
                button.setToolTip(title)
                button.setText("" if compact else title)
        if hasattr(self, "_toast") and self._toast.isVisible():
            self._toast.reposition(self.width(), 68)

    # ===================================================================== build
    def _build(self) -> None:
        central = QWidget()
        central.setObjectName("Root")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_sidebar())

        right = QWidget()
        right.setObjectName("Root")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        right_layout.addWidget(self._build_topbar())

        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setAccessibleName("Views")
        self.tabs.currentChanged.connect(self._select_tab)
        right_layout.addWidget(self.tabs)
        self.stack = QStackedWidget()
        right_layout.addWidget(self.stack, 1)
        root.addWidget(right, 1)

        # Pages
        self.dashboard_page = Downloads(self._app, self._theme)
        self.completed_page = Downloads(self._app, self._theme, True)
        self.new_download_page = NewDownloadPage(self._app, self._theme)
        self.queue_page = QueuePage(self._app, self._theme)
        self.active_page = ActivePage(self._app, self._theme)
        self.history_page = HistoryPage(self._app, self._theme)
        self.library_page = LibraryPage(self._app, self._theme)
        self.advanced_page = AdvancedOptionsPage(self._app, self._theme)
        self.cli_page = CliConsolePage(self._app, self._theme)
        self.settings_page = SettingsPage(self._app, self._theme)
        self._pages: dict[str, QWidget] = {
            "dashboard": self.dashboard_page,
            "completed": self.completed_page,
            "new_download": self.new_download_page,
            "queue": self.queue_page,
            "active": self.active_page,
            "overview": DashboardPage(self._app, self._theme),
            "history": self.history_page,
            "library": self.library_page,
            "advanced": self.advanced_page,
            "cli": self.cli_page,
            "settings": self.settings_page,
        }
        self._hosts = {}
        for key, page in self._pages.items():
            host = QScrollArea()
            host.setWidgetResizable(True)
            host.setFrameShape(QFrame.NoFrame)
            host.setWidget(page)
            page.setAutoFillBackground(False)
            self._hosts[key] = host
            self.stack.addWidget(host)

        self._toast = Toast(self._theme, central)
        self._toast.reposition(self.width(), 68)

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        self.sidebar = sidebar
        sidebar.setFixedWidth(206)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 16, 14, 12)
        layout.setSpacing(6)

        # Brand
        brand = QHBoxLayout()
        brand.setContentsMargins(4, 0, 4, 6)
        brand.setSpacing(10)
        brand.addWidget(
            IconTile(
                "download",
                self._theme,
                color_key="on_accent",
                tile_key="accent",
                size=38,
                icon_size=19,
                radius=11,
            )
        )
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        title = QLabel(APP_NAME)
        title.setObjectName("BrandTitle")
        subtitle = QLabel("DOWNLOAD MANAGER")
        subtitle.setObjectName("BrandSubtitle")
        brand_text.addWidget(title)
        brand_text.addWidget(subtitle)
        brand.addLayout(brand_text, 1)
        layout.addLayout(brand)

        # Navigation (scrollable so short windows never clip entries)
        nav_scroll = QScrollArea()
        nav_scroll.setObjectName("PageScroll")
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        nav_content = QWidget()
        nav_layout = QVBoxLayout(nav_content)
        nav_layout.setContentsMargins(0, 2, 2, 2)
        nav_layout.setSpacing(2)
        for section_index, (section_title, items) in enumerate(NAV_SECTIONS):
            section = QLabel(section_title.upper())
            section.setObjectName("SidebarSection")
            if section_index > 0:
                nav_layout.addSpacing(8)
            nav_layout.addWidget(section)
            for key, text, icon_name in items:
                button = IconButton(
                    text,
                    icon_name,
                    self._theme,
                    color_key="text_muted",
                    variant="nav",
                    size=17,
                )
                button.setCheckable(True)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(lambda _checked=False, k=key: self.navigate(k))
                nav_layout.addWidget(button)
                self._nav_buttons[key] = button
                self._nav_labels[key] = text
        nav_layout.addStretch(1)
        nav_scroll.setWidget(nav_content)
        layout.addWidget(nav_scroll, 1)

        # Engine status card
        engine_card = QFrame()
        engine_card.setObjectName("SidebarEngine")
        el = QVBoxLayout(engine_card)
        el.setContentsMargins(11, 9, 8, 9)
        el.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(6)
        self._engine_dot = QLabel("●")
        self._engine_dot.setObjectName("EngineDot")
        self._engine_dot.setFixedWidth(14)
        top.addWidget(self._engine_dot)
        self._engine_title = QLabel("Checking yt-dlp…")
        self._engine_title.setStyleSheet(
            "font-size: 12px; font-weight: 700; background: transparent;"
        )
        top.addWidget(self._engine_title, 1)
        self._engine_button = IconButton(
            "",
            "chevron_right",
            self._theme,
            color_key="text_muted",
            variant="icon",
            icon_only=True,
            tooltip="Open Dependencies settings",
        )
        self._engine_button.setFixedSize(24, 24)
        self._engine_button.clicked.connect(self._open_dependencies)
        top.addWidget(self._engine_button)
        el.addLayout(top)
        self._engine_detail = QLabel("")
        self._engine_detail.setWordWrap(True)
        self._engine_detail.setStyleSheet("font-size: 11px; background: transparent;")
        el.addWidget(self._engine_detail)
        layout.addWidget(engine_card)

        # Settings + version footer
        settings_button = IconButton(
            "Settings",
            "settings",
            self._theme,
            color_key="text_muted",
            variant="nav",
            size=17,
        )
        settings_button.setCheckable(True)
        settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_button.clicked.connect(
            lambda _checked=False: self.navigate("settings")
        )
        layout.addWidget(settings_button)
        self._nav_buttons["settings"] = settings_button
        self._nav_labels["settings"] = "Settings"
        footer = QLabel(f"Version {APP_VERSION}  ·  MIT License")
        footer.setObjectName("SidebarSection")
        footer.setStyleSheet("padding: 2px 4px 0 4px;")
        layout.addWidget(footer)
        self.collapse_items = [
            title,
            subtitle,
            engine_card,
            footer,
            *nav_content.findChildren(QLabel),
        ]
        return sidebar

    def _build_topbar(self) -> QFrame:
        topbar = QFrame()
        topbar.setObjectName("TopBar")
        topbar.setFixedHeight(60)
        layout = QHBoxLayout(topbar)
        layout.setContentsMargins(24, 0, 18, 0)
        layout.setSpacing(8)

        title_col = QVBoxLayout()
        title_col.setSpacing(0)
        title_col.setContentsMargins(0, 6, 0, 6)
        self._top_title = QLabel("Dashboard")
        self._top_title.setObjectName("PageTitle")
        self._top_subtitle = QLabel("Workspace")
        self._top_subtitle.setObjectName("PageSubtitle")
        title_col.addWidget(self._top_title)
        title_col.addWidget(self._top_subtitle)
        layout.addLayout(title_col)
        layout.addStretch(1)

        self._engine_pill = IconButton(
            "", "alert", self._theme, color_key="warning", variant="chip", size=13
        )
        self._engine_pill.clicked.connect(self._open_dependencies)
        self._engine_pill.hide()
        layout.addWidget(self._engine_pill, 0, Qt.AlignmentFlag.AlignVCenter)

        self._speed_pill = QLabel("Idle")
        self._speed_pill.setProperty("role", "pill")
        self._speed_pill.setToolTip(
            "Live aggregate download speed and active task count"
        )
        layout.addWidget(self._speed_pill, 0, Qt.AlignmentFlag.AlignVCenter)

        self._theme_button = IconButton(
            "",
            "sun",
            self._theme,
            color_key="text_muted",
            variant="icon",
            icon_only=True,
            tooltip="Switch theme",
        )
        self._theme_button.clicked.connect(self._toggle_theme)
        layout.addWidget(self._theme_button, 0, Qt.AlignmentFlag.AlignVCenter)

        self._settings_shortcut_button = IconButton(
            "",
            "settings",
            self._theme,
            color_key="text_muted",
            variant="icon",
            icon_only=True,
            tooltip="Settings (Ctrl+,)",
        )
        self._settings_shortcut_button.clicked.connect(
            lambda: self.navigate("settings")
        )
        layout.addWidget(
            self._settings_shortcut_button, 0, Qt.AlignmentFlag.AlignVCenter
        )
        return topbar

    def _build_shortcuts(self) -> None:
        for index, key in enumerate(_SHORTCUT_ORDER, start=1):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index}"), self)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.activated.connect(lambda k=key: self.navigate(k))
        settings_shortcut = QShortcut(QKeySequence("Ctrl+,"), self)
        settings_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        settings_shortcut.activated.connect(lambda: self.navigate("settings"))
        new_shortcut = QShortcut(QKeySequence("Ctrl+N"), self)
        new_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        new_shortcut.activated.connect(lambda: self.navigate("dashboard"))
        for seq in ("Ctrl+Enter", "Ctrl+Return"):
            shortcut = QShortcut(QKeySequence(seq), self.dashboard_page)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(self.dashboard_page.composer.analyze.click)

    # =================================================================== signals
    def _connect(self) -> None:
        bus = self._app.events
        for page in (
            self._pages["overview"],
            self.new_download_page,
            self.queue_page,
            self.active_page,
        ):
            page.navigate_requested.connect(self.navigate)
        self.history_page.navigate_requested.connect(self.navigate)
        self.history_page.details_requested.connect(self.open_details)
        self.library_page.navigate_requested.connect(self.navigate)
        self.library_page.details_requested.connect(self.open_details)
        self.active_page.details_requested.connect(self.open_details)
        self.advanced_page.open_cli_requested.connect(self._send_to_cli)

        bus.notification.connect(self._on_notification)
        bus.stats_changed.connect(self._on_stats_changed)
        bus.queue_changed.connect(self._on_stats_changed)
        bus.download_added.connect(lambda _t: self._on_stats_changed())
        bus.download_removed.connect(lambda _id: self._on_stats_changed())
        bus.settings_changed.connect(self._on_setting_changed)
        bus.engine_changed.connect(self._on_engine_changed)
        self._app.ytdlp.changed.connect(self._refresh_engine_card)
        self._app.ffmpeg.changed.connect(self._refresh_engine_card)
        self._theme.changed.connect(self._on_theme_changed)

    # ================================================================= navigation
    def _resolve_startup_page(self) -> str:
        behavior = self._app.settings.get_str("ui.startup_behavior", "dashboard")
        if behavior == "last":
            last = self._app.settings.get_str("ui.last_page", "dashboard")
            return last if last in self._pages else "dashboard"
        return behavior if behavior in self._pages else "dashboard"

    def navigate(self, key: str, *, persist: bool = True) -> None:
        if key not in self._pages:
            return
        page = self._pages[key]
        self._current_key = key
        self.stack.setCurrentWidget(self._hosts[key])
        if key == "dashboard":
            self.dashboard_page.composer.url.setFocus()
        self._sync_nav()
        self._update_topbar_title()
        on_show = getattr(page, "on_show", None)
        if callable(on_show):
            try:
                on_show()
            except Exception:
                logger.exception("Page %s failed to refresh on show", key)
        if persist and self._app.settings.get_str("ui.last_page", "dashboard") != key:
            try:
                self._app.settings.set("ui.last_page", key)
            except Exception:
                logger.exception("Could not persist last page")

    def _select_tab(self, index: int) -> None:
        if index >= 0:
            self.navigate(self.tabs.tabData(index))

    def _sync_nav(self) -> None:
        parent = PARENT.get(self._current_key, self._current_key)
        items = SUBPAGES.get(parent, ())
        self.tabs.blockSignals(True)
        if self.tabs.tabData(0) != parent:
            while self.tabs.count():
                self.tabs.removeTab(0)
            for key, title in items:
                self.tabs.setTabData(self.tabs.addTab(title), key)
        for index, (key, _) in enumerate(items):
            if key == self._current_key:
                self.tabs.setCurrentIndex(index)
        self.tabs.blockSignals(False)
        self.tabs.setVisible(bool(items))
        for key, button in self._nav_buttons.items():
            active = key == parent
            button.blockSignals(True)
            button.setChecked(active)
            button.blockSignals(False)
            button.set_color_key("accent" if active else "text_muted")

    def _update_topbar_title(self) -> None:
        title, section = PAGE_META.get(
            self._current_key, (self._current_key.title(), "")
        )
        self._top_title.setText(title)
        self._top_subtitle.setText(section)

    def _open_dependencies(self) -> None:
        self.navigate("settings")
        self.settings_page.show_dependencies()

    def _send_to_cli(self, token: str) -> None:
        self.navigate("cli")
        self.cli_page.insert_command(token)

    # ==================================================================== details
    def open_details(self, task_id: str) -> None:
        existing = self._detail_dialogs.get(task_id)
        if existing is not None:
            try:
                if existing.isVisible():
                    existing.raise_()
                    existing.activateWindow()
                    existing.refresh_now()
                    return
            except RuntimeError:
                pass
            self._detail_dialogs.pop(task_id, None)
        dialog = TaskDetailDialog(self._app, self._theme, task_id, self)
        self._detail_dialogs[task_id] = dialog
        dialog.finished.connect(
            lambda _result, tid=task_id: self._detail_dialogs.pop(tid, None)
        )
        dialog.show()
        dialog.raise_()

    # ==================================================================== theme
    def _refresh_theme_button(self) -> None:
        if self._theme.name == "dark":
            self._theme_button.set_icon("sun", "warning")
            self._theme_button.setToolTip("Switch to light theme")
        else:
            self._theme_button.set_icon("moon", "accent")
            self._theme_button.setToolTip("Switch to dark theme")

    def _toggle_theme(self) -> None:
        new_mode = self._theme.toggle()
        try:
            self._app.settings.set("ui.theme", new_mode)
        except Exception:
            logger.exception("Could not persist theme")
        self._refresh_theme_button()

    def _on_theme_changed(self, _name: str) -> None:
        self._refresh_theme_button()
        self._refresh_engine_card()

    def _on_setting_changed(self, key: str) -> None:
        if key == "ui.theme":
            mode = self._app.settings.get_str("ui.theme", "dark")
            if mode != self._theme.mode:
                self._theme.set_mode(mode)
        self._refresh_theme_button()

    # ==================================================================== engine
    def _on_engine_changed(self) -> None:
        self._refresh_engine_card()
        self._refresh_topbar()

    def _refresh_engine_card(self, *_args) -> None:
        info = self._app.ytdlp.info
        ffmpeg = self._app.ffmpeg.info
        p = self._theme.palette
        probing = self._app.ytdlp.is_probing
        ff_probing = self._app.ffmpeg.is_probing
        if probing:
            dot_key, title = "warning", "Detecting yt-dlp…"
            detail = "Checking executable and reading --help"
        elif info.available:
            dot_key, title = "success", f"yt-dlp {info.version or 'detected'}"
            if ff_probing:
                detail = "Checking FFmpeg…"
            elif ffmpeg.available:
                detail = f"FFmpeg {ffmpeg.ffmpeg_version or 'ready'}" + (
                    "" if ffmpeg.ffprobe_available else " (ffprobe missing)"
                )
            else:
                detail = "FFmpeg not found (optional)"
        else:
            dot_key, title = "danger", "yt-dlp not detected"
            detail = "Open Settings → Dependencies to configure it"
        self._engine_dot.setStyleSheet(
            f"color: {p[dot_key]}; font-size: 13px; background: transparent; font-weight: 700;"
        )
        self._engine_title.setText(title)
        self._engine_title.setStyleSheet(
            f"font-size: 12px; font-weight: 700; color: {p['text']}; background: transparent;"
        )
        self._engine_title.setToolTip(
            f"{info.path}  ·  {info.source_label}"
            if info.available
            else (info.error or "yt-dlp not detected")
        )
        self._engine_detail.setText(detail)
        self._engine_detail.setStyleSheet(
            f"font-size: 11px; color: {p['text_muted'] if dot_key != 'danger' else p['text_faint']}; background: transparent;"
        )

        # Top-bar warning pill
        if probing or self._app.ytdlp.is_probing:
            self._engine_pill.setText("Detecting yt-dlp…")
            self._engine_pill.set_color_key("text_muted")
            self._engine_pill.show()
        elif not info.available:
            self._engine_pill.setText("yt-dlp missing — configure")
            self._engine_pill.set_color_key("warning")
            self._engine_pill.show()
        else:
            self._engine_pill.hide()

    # ==================================================================== topbar
    def _on_stats_changed(self, *_args) -> None:
        self._refresh_topbar()

    def _refresh_topbar(self) -> None:
        try:
            summary = self._app.downloads.stats()
            speed = self._app.downloads.aggregate_speed()
        except Exception:  # noqa: BLE001 - topbar is best-effort
            return
        active = summary.active
        if active:
            text = f"{format_speed(speed)}  ·  {active} running"
        elif summary.paused:
            text = f"{summary.paused} paused"
        elif summary.pending:
            text = f"{summary.pending} queued"
        else:
            text = "Idle"
        self._speed_pill.setText(text)
        if summary.active or summary.paused or summary.pending:
            self._speed_pill.setStyleSheet(
                f"color: {self._theme.color('text')};" if summary.active else ""
            )
        title = APP_NAME
        if active or summary.paused:
            title += f" — {active + summary.paused} active"
        self.setWindowTitle(title)

    # ===================================================================== toasts
    def _on_notification(self, level: str, title: str, message: str) -> None:
        if not self._app.settings.get_bool("ui.notifications", True):
            logger.info("Notification (%s) %s: %s", level, title, message)
            return
        self._toast.show_message(level, title, message)
        self._toast.reposition(self.width(), 68)


__all__ = ["NAV_SECTIONS", "PAGE_META", "MainWindow"]
