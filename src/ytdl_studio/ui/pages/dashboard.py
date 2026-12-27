"""Dashboard: live queue statistics, 14-day activity, and engine health."""

from __future__ import annotations

import shutil
from datetime import date, datetime, timezone
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.downloads.models import ActivityPoint, DownloadStatus, DownloadTask, QueueSummary
from ytdl_studio.ui.components.common import (
    Badge,
    EmptyState,
    IconButton,
    IconTile,
    PageHeader,
    card,
    hline,
    label,
    status_tone,
)
from ytdl_studio.ui.theme import ThemeManager
from ytdl_studio.utils.formatting import format_bytes, format_speed, format_timestamp, truncate


class ActivityChart(QWidget):
    """Custom-painted 14-day activity chart (completed / failed per day)."""

    def __init__(self, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._points: list[ActivityPoint] = []
        self.setMinimumHeight(210)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(220)
        theme.changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _name: str) -> None:
        self.update()

    def set_points(self, points: list[ActivityPoint]) -> None:
        self._points = list(points)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p = self._theme.palette
        width, height = self.width(), self.height()
        left, right, top, bottom = 34.0, 8.0, 12.0, 28.0
        plot = QRectF(left, top, max(10.0, width - left - right), max(10.0, height - top - bottom))
        points = self._points
        if not points:
            painter.setPen(QPen(QColor(p["text_faint"])))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No activity data yet")
            painter.end()
            return
        peak = max((pt.completed + pt.failed for pt in points), default=0)
        ceiling = 4 if peak <= 4 else ((peak + 3) // 4) * 4
        steps = 4
        # Grid lines and Y labels.
        small_font = self._theme.ui_font(8)
        painter.setFont(small_font)
        for step in range(steps + 1):
            value = ceiling * step // steps
            y = plot.bottom() - (plot.height() * step / steps)
            painter.setPen(QPen(QColor(p["chart_grid"]), 1))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(QPen(QColor(p["text_faint"])))
            painter.drawText(QRectF(0, y - 8, left - 8, 16), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), str(value))

        today_iso = datetime.now(timezone.utc).date().isoformat()
        group = plot.width() / max(1, len(points))
        bar_w = max(4.0, min(9.0, group * 0.24))
        gap = max(2.0, bar_w * 0.35)
        for index, point in enumerate(points):
            center_x = plot.left() + group * index + group / 2.0
            if point.day == today_iso:
                highlight = QPainterPath()
                highlight.addRoundedRect(QRectF(center_x - group * 0.42, top, group * 0.84, plot.height()), 7, 7)
                painter.fillPath(highlight, self._theme.qcolor("surface_alt"))
            for value, color_key, offset in (
                (point.completed, "success", -(bar_w + gap) / 2.0),
                (point.failed, "danger", (bar_w + gap) / 2.0),
            ):
                if value <= 0:
                    continue
                bar_h = max(3.0, plot.height() * min(value, ceiling) / ceiling)
                x = center_x + offset - bar_w / 2.0
                y = plot.bottom() - bar_h
                path = QPainterPath()
                radius = min(3.0, bar_w / 2.0)
                path.addRoundedRect(QRectF(x, y, bar_w, bar_h), radius, radius)
                painter.fillPath(path, self._theme.qcolor(color_key))
            # X label: weekday initial + date number, compact.
            try:
                parsed = date.fromisoformat(point.day)
                text = f"{parsed.strftime('%a')[:2]} {parsed.day}"
            except ValueError:
                text = point.day[-5:]
            painter.setPen(QPen(QColor(p["text_muted"] if point.day == today_iso else p["text_faint"])))
            painter.drawText(
                QRectF(center_x - group / 2.0, plot.bottom() + 7, group, 18),
                int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                text,
            )
        painter.end()


class StatCard(QFrame):
    def __init__(self, theme: ThemeManager, icon_name: str, color_key: str, tile_key: str, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 15, 16, 15)
        layout.setSpacing(9)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.tile = IconTile(icon_name, theme, color_key=color_key, tile_key=tile_key, size=36, icon_size=18)
        top.addWidget(self.tile)
        top.addStretch(1)
        self.caption_badge = Badge("", "muted")
        top.addWidget(self.caption_badge, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)
        self.value_label = label("0", "stat_value")
        layout.addWidget(self.value_label)
        self.title_label = label(title, "stat_label")
        layout.addWidget(self.title_label)
        self.detail_label = label("", "faint")
        layout.addWidget(self.detail_label)

    def set_data(self, value: str, detail: str, badge_text: str = "", badge_tone: str = "muted") -> None:
        self.value_label.setText(value)
        self.detail_label.setText(detail)
        self.caption_badge.setVisible(bool(badge_text))
        if badge_text:
            self.caption_badge.set_state(badge_text, badge_tone)


class DashboardPage(QWidget):
    navigate_requested = Signal(str)

    def __init__(self, app: ApplicationContext, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._app = app
        self._theme = theme
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(180)
        self._refresh_timer.timeout.connect(self.refresh)
        self._recent_widgets: list[QWidget] = []
        self._build()
        self._connect()
        self.refresh()

    # ------------------------------------------------------------------ layout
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
        root.setSpacing(18)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        root.addWidget(PageHeader(
            "Dashboard",
            "Your download workspace at a glance — live queue health, activity, and engine status.",
            self._theme,
        ))

        # Hero banner
        hero = QFrame()
        hero.setProperty("role", "hero")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(24, 22, 24, 22)
        hero_layout.setSpacing(18)
        hero_text = QVBoxLayout()
        hero_text.setSpacing(8)
        hero_text.addWidget(label("Bring any video or audio offline.", "hero_title", wrap=True))
        hero_text.addWidget(label(
            "Paste a link, pick a format, and let YTDL Studio run yt-dlp with real progress, resumable queues, and full access to advanced options.",
            "hero_text", wrap=True,
        ))
        hero_buttons = QHBoxLayout()
        hero_buttons.setSpacing(10)
        self.new_button = IconButton("New Download", "plus", self._theme, color_key="on_accent", variant="primary")
        self.new_button.clicked.connect(lambda: self.navigate_requested.emit("new_download"))
        self.queue_button = IconButton("Open Queue", "queue", self._theme, color_key="text", variant="secondary")
        self.queue_button.clicked.connect(lambda: self.navigate_requested.emit("queue"))
        self.cli_button = IconButton("CLI Console", "terminal", self._theme, color_key="text", variant="ghost")
        self.cli_button.clicked.connect(lambda: self.navigate_requested.emit("cli"))
        hero_buttons.addWidget(self.new_button)
        hero_buttons.addWidget(self.queue_button)
        hero_buttons.addWidget(self.cli_button)
        hero_buttons.addStretch(1)
        hero_text.addSpacing(4)
        hero_text.addLayout(hero_buttons)
        hero_layout.addLayout(hero_text, 1)
        hero_art = IconTile("download", self._theme, color_key="on_accent", tile_key="accent", size=76, icon_size=36, radius=22)
        hero_layout.addWidget(hero_art, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(hero)

        # Stat cards
        stats_grid = QGridLayout()
        stats_grid.setHorizontalSpacing(14)
        stats_grid.setVerticalSpacing(14)
        self.card_active = StatCard(self._theme, "activity", "accent", "accent_soft", "Active downloads")
        self.card_queued = StatCard(self._theme, "clock", "info", "info_soft", "Queued")
        self.card_completed = StatCard(self._theme, "check_circle", "success", "success_soft", "Completed")
        self.card_failed = StatCard(self._theme, "alert_circle", "danger", "danger_soft", "Failed")
        for col, widget in enumerate((self.card_active, self.card_queued, self.card_completed, self.card_failed)):
            stats_grid.addWidget(widget, 0, col)
            stats_grid.setColumnStretch(col, 1)
        root.addLayout(stats_grid)

        # Main two-column area
        columns = QHBoxLayout()
        columns.setSpacing(16)
        columns.setAlignment(Qt.AlignmentFlag.AlignTop)

        left_col = QVBoxLayout()
        left_col.setSpacing(16)
        # Activity card
        activity_card = card()
        act_layout = QVBoxLayout(activity_card)
        act_layout.setContentsMargins(18, 16, 18, 14)
        act_layout.setSpacing(6)
        act_head = QHBoxLayout()
        act_title_col = QVBoxLayout()
        act_title_col.setSpacing(2)
        act_title_col.addWidget(label("Download activity", "h2"))
        act_title_col.addWidget(label("Completed and failed downloads per day, last 14 days", "muted"))
        act_head.addLayout(act_title_col, 1)
        legend = QHBoxLayout()
        legend.setSpacing(12)
        legend.addWidget(self._legend_dot("success", "Completed"))
        legend.addWidget(self._legend_dot("danger", "Failed"))
        act_head.addLayout(legend)
        act_layout.addLayout(act_head)
        self.chart = ActivityChart(self._theme)
        act_layout.addWidget(self.chart)
        left_col.addWidget(activity_card)

        # Recent downloads card
        recent_card = card()
        recent_layout = QVBoxLayout(recent_card)
        recent_layout.setContentsMargins(18, 16, 18, 14)
        recent_layout.setSpacing(10)
        recent_head = QHBoxLayout()
        recent_head.addWidget(label("Recent downloads", "h2"), 1)
        view_all = IconButton("View history", "arrow_right", self._theme, color_key="accent", variant="link")
        view_all.clicked.connect(lambda: self.navigate_requested.emit("history"))
        recent_head.addWidget(view_all)
        recent_layout.addLayout(recent_head)
        self.recent_container = QVBoxLayout()
        self.recent_container.setSpacing(4)
        recent_layout.addLayout(self.recent_container)
        left_col.addWidget(recent_card)
        columns.addLayout(left_col, 3)

        right_col = QVBoxLayout()
        right_col.setSpacing(16)
        # Engine status card
        engine_card = card()
        eng_layout = QVBoxLayout(engine_card)
        eng_layout.setContentsMargins(18, 16, 18, 16)
        eng_layout.setSpacing(12)
        eng_head = QHBoxLayout()
        eng_head.addWidget(label("Engine status", "h2"), 1)
        refresh_engine = IconButton("", "refresh", self._theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Re-detect yt-dlp and FFmpeg")
        refresh_engine.clicked.connect(self._app.refresh_engines)
        eng_head.addWidget(refresh_engine)
        eng_layout.addLayout(eng_head)
        self.ytdlp_row = self._engine_row("yt-dlp", "yt-dlp not detected")
        self.ffmpeg_row = self._engine_row("FFmpeg", "FFmpeg not detected")
        eng_layout.addWidget(self.ytdlp_row["frame"])
        eng_layout.addWidget(hline())
        eng_layout.addWidget(self.ffmpeg_row["frame"])
        eng_layout.addWidget(hline())
        manage_btn = IconButton("Manage dependencies", "sliders", self._theme, color_key="text", variant="ghost")
        manage_btn.clicked.connect(lambda: self.navigate_requested.emit("settings"))
        eng_layout.addWidget(manage_btn, 0, Qt.AlignmentFlag.AlignLeft)
        right_col.addWidget(engine_card)

        # Storage / live throughput card
        storage_card = card()
        stor_layout = QVBoxLayout(storage_card)
        stor_layout.setContentsMargins(18, 16, 18, 16)
        stor_layout.setSpacing(10)
        stor_layout.addWidget(label("Throughput & storage", "h2"))
        self.speed_row = self._metric_row("Current speed", "—")
        self.data_row = self._metric_row("Completed data", "0 B")
        self.space_row = self._metric_row("Free disk space", "—")
        self.folder_row = self._metric_row("Download folder", "—", wrap=True)
        for row in (self.speed_row, self.data_row, self.space_row, self.folder_row):
            stor_layout.addWidget(row["frame"])
        self.open_folder_btn = IconButton("Open download folder", "folder", self._theme, color_key="text", variant="ghost")
        self.open_folder_btn.clicked.connect(self._open_download_folder)
        stor_layout.addWidget(self.open_folder_btn, 0, Qt.AlignmentFlag.AlignLeft)
        right_col.addWidget(storage_card)
        right_col.addStretch(1)
        columns.addLayout(right_col, 1)
        root.addLayout(columns)
        root.addStretch(1)

    def _legend_dot(self, color_key: str, text: str) -> QWidget:
        holder = QWidget()
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        dot = QLabel()
        dot.setFixedSize(9, 9)
        dot.setStyleSheet(f"background: {self._theme.color(color_key)}; border-radius: 4px;")
        theme = self._theme

        def recolor(_name: str = "") -> None:
            dot.setStyleSheet(f"background: {theme.color(color_key)}; border-radius: 4px;")

        theme.changed.connect(recolor)
        layout.addWidget(dot)
        layout.addWidget(label(text, "caption"))
        return holder

    def _engine_row(self, icon_name: str, fallback: str) -> dict[str, QWidget]:
        frame = QWidget()
        row = QHBoxLayout(frame)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        tile = IconTile(icon_name, self._theme, color_key="accent", tile_key="accent_soft", size=34, icon_size=17)
        row.addWidget(tile)
        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        title = label(fallback, "h3")
        detail = label("", "faint", wrap=True)
        text_col.addWidget(title)
        text_col.addWidget(detail)
        row.addLayout(text_col, 1)
        status = Badge("Checking…", "muted")
        row.addWidget(status, 0, Qt.AlignmentFlag.AlignTop)
        return {"frame": frame, "tile": tile, "title": title, "detail": detail, "status": status}

    def _metric_row(self, title: str, value: str, *, wrap: bool = False) -> dict[str, QWidget]:
        frame = QWidget()
        row = QHBoxLayout(frame)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        title_label = label(title, "muted")
        title_label.setFixedWidth(112)
        row.addWidget(title_label, 0, Qt.AlignmentFlag.AlignTop)
        value_label = label(value, "h3", wrap=wrap)
        value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(value_label, 1)
        return {"frame": frame, "value": value_label}

    # ---------------------------------------------------------------- signals
    def _connect(self) -> None:
        bus = self._app.events
        bus.stats_changed.connect(self._schedule_refresh)
        bus.queue_changed.connect(self._schedule_refresh)
        bus.download_added.connect(self._schedule_refresh)
        bus.download_updated.connect(self._schedule_refresh)
        bus.download_removed.connect(self._schedule_refresh)
        bus.engine_changed.connect(self._schedule_refresh)
        bus.settings_changed.connect(lambda _key: self._schedule_refresh())

    def _schedule_refresh(self, *_args) -> None:
        if self.isVisible():
            self._refresh_timer.start()

    def on_show(self) -> None:
        self.refresh()

    # ---------------------------------------------------------------- refresh
    def refresh(self) -> None:
        downloads = self._app.downloads
        summary: QueueSummary = downloads.stats()
        recent_tasks = downloads.all_tasks()[:5]
        # Data shown here is computed from persisted tasks and live manager
        # state; nothing is hard-coded or simulated.
        self.card_active.set_data(
            str(summary.active + summary.paused),
            f"{summary.active} running · {summary.paused} paused",
            "LIVE" if summary.active else "",
            "accent",
        )
        self.card_queued.set_data(str(summary.pending), f"Concurrency limit: {downloads.max_concurrent()}", "", "muted")
        self.card_completed.set_data(str(summary.completed), f"{format_bytes(summary.total_bytes)} downloaded", "", "muted")
        self.card_failed.set_data(str(summary.failed), f"{summary.cancelled} cancelled · {summary.total} total", "", "muted")

        self.chart.set_points(self._app.download_repo.activity(days=14))

        self._refresh_recent(recent_tasks)
        self._refresh_engines()
        self._refresh_metrics(summary)

    def _refresh_engines(self) -> None:
        info = self._app.ytdlp.info
        row = self.ytdlp_row
        if self._app.ytdlp.is_probing:
            row["title"].setText("Detecting yt-dlp…")
            row["detail"].setText("Running yt-dlp --version and --help")
            row["status"].set_state("Checking", "muted")
        elif info.available:
            row["title"].setText(f"yt-dlp {info.version}")
            catalog = info.help_catalog
            help_text = f"{len(catalog.options)} CLI options indexed" if catalog.loaded else "Help catalog unavailable"
            row["detail"].setText(f"{info.source_label} · {help_text}")
            row["status"].set_state("Ready", "success")
            latest = self._app.updates.latest_version
            from ytdl_studio.engine.version_manager import is_newer_version

            if latest and info.version and is_newer_version(latest, info.version):
                row["status"].set_state(f"Update {latest}", "warning")
        else:
            row["title"].setText("yt-dlp not detected")
            row["detail"].setText(info.error or "Install yt-dlp or configure its path in Settings → Dependencies.")
            row["status"].set_state("Missing", "danger")
        row["tile"].set_icon("terminal", "accent" if info.available else "danger")

        ff = self._app.ffmpeg.info
        frow = self.ffmpeg_row
        if self._app.ffmpeg.is_probing:
            frow["title"].setText("Detecting FFmpeg…")
            frow["detail"].setText("Probing ffmpeg and ffprobe")
            frow["status"].set_state("Checking", "muted")
        elif ff.available:
            frow["title"].setText(f"FFmpeg {ff.ffmpeg_version or 'detected'}")
            detail = "ffprobe ready" if ff.ffprobe_available else "ffprobe missing — some processing limited"
            frow["detail"].setText(f"{ff.source.capitalize()} install · {detail}")
            frow["status"].set_state("Ready", "success" if ff.ffprobe_available else "warning")
        else:
            frow["title"].setText("FFmpeg not detected")
            frow["detail"].setText("Merging, audio conversion, embedding and SponsorBlock removal need FFmpeg. Single-file downloads still work.")
            frow["status"].set_state("Optional", "warning")
        frow["tile"].set_icon("film", "accent" if ff.available else "warning")

    def _refresh_metrics(self, summary: QueueSummary) -> None:
        self.speed_row["value"].setText(format_speed(self._app.downloads.aggregate_speed()))
        self.data_row["value"].setText(format_bytes(summary.total_bytes))
        folder = Path(self._app.settings.get_str("download.directory")).expanduser()
        self.folder_row["value"].setText(str(folder))
        self.folder_row["value"].setToolTip(str(folder))
        try:
            target = folder if folder.exists() else folder.parent
            usage = shutil.disk_usage(str(target))
            free_text = f"{format_bytes(usage.free)} free of {format_bytes(usage.total)}"
            self.space_row["value"].setText(free_text)
            self.space_row["value"].setToolTip("Free space on the volume containing the download folder.")
        except OSError:
            self.space_row["value"].setText("—")

    def _refresh_recent(self, tasks: list[DownloadTask]) -> None:
        while self.recent_container.count():
            item = self.recent_container.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if not tasks:
            empty = EmptyState(
                self._theme, "download", "No downloads yet",
                "Your most recent downloads will appear here. Start with the New Download page.",
            )
            empty.layout().setContentsMargins(12, 18, 12, 18)
            self.recent_container.addWidget(empty)
            return
        for index, task in enumerate(tasks):
            if index > 0:
                self.recent_container.addWidget(hline())
            self.recent_container.addWidget(self._recent_row(task))

    def _recent_row(self, task: DownloadTask) -> QWidget:
        frame = QFrame()
        frame.setProperty("role", "recent_row")
        frame.setStyleSheet(
            "QFrame[role=\"recent_row\"] { background: transparent; border: none; border-radius: 10px; }"
        )
        row = QHBoxLayout(frame)
        row.setContentsMargins(6, 7, 6, 7)
        row.setSpacing(11)
        kind = "music" if task.media_kind == "audio" else "film"
        row.addWidget(IconTile(kind, self._theme, color_key="accent" if task.media_kind != "audio" else "purple",
                               tile_key="accent_soft" if task.media_kind != "audio" else "purple_soft", size=34, icon_size=16))
        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        title = label(truncate(task.display_title, 62), "h3")
        title.setToolTip(task.title or task.url)
        subtitle_text = " · ".join(part for part in (
            task.extractor,
            task.uploader,
            format_bytes(task.downloaded_bytes) if task.status.is_terminal else format_timestamp(task.created_at),
        ) if part)
        text_col.addWidget(title)
        text_col.addWidget(label(subtitle_text or task.url, "faint"))
        row.addLayout(text_col, 1)
        row.addWidget(Badge(task.status.label, status_tone(task.status)), 0, Qt.AlignmentFlag.AlignVCenter)
        return frame

    def _open_download_folder(self) -> None:
        from ytdl_studio.ui.desktop import open_local_path

        folder = Path(self._app.settings.get_str("download.directory")).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
        ok, message = open_local_path(folder)
        if not ok:
            self._app.events.notification.emit("warning", "Could not open folder", message)
