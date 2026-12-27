"""Reusable presentational widgets used across all pages."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.downloads.models import DownloadStatus
from ytdl_studio.services.thumbnail_service import ThumbnailService
from ytdl_studio.ui.components.icons import icon, icon_pixmap
from ytdl_studio.ui.theme import ThemeManager, repolish


# --------------------------------------------------------------------- helpers
def label(text: str = "", role: str = "", *, wrap: bool = False, parent: QWidget | None = None) -> QLabel:
    widget = QLabel(text, parent)
    if role:
        widget.setProperty("role", role)
    if wrap:
        widget.setWordWrap(True)
    return widget


def hline() -> QFrame:
    line = QFrame()
    line.setProperty("role", "divider")
    line.setFixedHeight(1)
    return line


def status_tone(status: DownloadStatus) -> str:
    return {
        DownloadStatus.PENDING: "info",
        DownloadStatus.EXTRACTING: "accent",
        DownloadStatus.DOWNLOADING: "accent",
        DownloadStatus.PROCESSING: "purple",
        DownloadStatus.PAUSED: "warning",
        DownloadStatus.COMPLETED: "success",
        DownloadStatus.FAILED: "danger",
        DownloadStatus.CANCELLED: "muted",
    }.get(status, "muted")


def kind_icon(media_kind: str) -> str:
    return "music" if media_kind == "audio" else "film"


def extension_from_paths(paths: tuple[str, ...] | list[str], fallback: str = "") -> str:
    from pathlib import Path

    for path in paths:
        suffix = Path(path).suffix.lower().lstrip(".")
        if suffix:
            return suffix
    return fallback


class IconButton(QPushButton):
    """A push button whose tinted icon follows the active theme automatically."""

    def __init__(
        self,
        text: str = "",
        icon_name: str = "",
        theme: ThemeManager | None = None,
        *,
        color_key: str = "text",
        size: int = 16,
        variant: str = "secondary",
        icon_only: bool = False,
        tooltip: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self._theme = theme
        self._icon_name = icon_name
        self._color_key = color_key
        self._icon_size = size
        self.setProperty("variant", variant)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if icon_only:
            self.setFixedSize(32, 32)
            self.setProperty("variant", "icon_danger" if variant == "icon_danger" else "icon")
        if tooltip:
            self.setToolTip(tooltip)
        if icon_name:
            self._refresh_icon()
        if theme is not None:
            theme.changed.connect(self._on_theme_changed)

    def set_icon(self, icon_name: str, color_key: str | None = None) -> None:
        self._icon_name = icon_name
        if color_key is not None:
            self._color_key = color_key
        self._refresh_icon()

    def set_color_key(self, color_key: str) -> None:
        self._color_key = color_key
        self._refresh_icon()

    def _on_theme_changed(self, _name: str) -> None:
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        if self._theme is None or not self._icon_name:
            return
        self.setIcon(icon(self._icon_name, self._theme.color(self._color_key), size=self._icon_size))
        self.setIconSize(QSize(self._icon_size, self._icon_size))


class CollapsibleSection(QWidget):
    """A compact disclosure header with a hidden body by default."""

    def __init__(
        self,
        title: str,
        theme: ThemeManager,
        *,
        subtitle: str = "",
        expanded: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.header = IconButton(title, "chevron_right", theme, color_key="text_muted", variant="collapse")
        self.header.setCheckable(True)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.setToolTip("Show or hide advanced format options")
        self.header.toggled.connect(self.set_expanded)
        layout.addWidget(self.header)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(2, 2, 2, 0)
        self.body_layout.setSpacing(8)
        if subtitle:
            self.body_layout.addWidget(label(subtitle, "faint", wrap=True))
        layout.addWidget(self.body)
        self.set_expanded(expanded)

    @property
    def is_expanded(self) -> bool:
        return self.header.isChecked()

    def set_expanded(self, expanded: bool) -> None:
        expanded = bool(expanded)
        if self.header.isChecked() != expanded:
            self.header.blockSignals(True)
            self.header.setChecked(expanded)
            self.header.blockSignals(False)
        self.body.setVisible(expanded)
        self.header.set_icon(
            "chevron_down" if expanded else "chevron_right",
            "accent" if expanded else "text_muted",
        )


class Badge(QLabel):
    def __init__(self, text: str = "", tone: str = "muted", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setProperty("role", "badge")
        self.setProperty("tone", tone)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def set_state(self, text: str, tone: str) -> None:
        changed = text != self.text() or tone != self.property("tone")
        self.setText(text)
        if tone != self.property("tone"):
            self.setProperty("tone", tone)
            repolish(self)
        if changed:
            self.adjustSize()


class IconTile(QFrame):
    """Rounded square tile holding a tinted icon."""

    def __init__(
        self,
        icon_name: str,
        theme: ThemeManager,
        *,
        color_key: str = "accent",
        tile_key: str = "accent_soft",
        size: int = 40,
        icon_size: int = 20,
        radius: int = 11,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._icon_size = icon_size
        self._theme = theme
        self._color_key = color_key
        self._tile_key = tile_key
        self._radius = radius
        self.setFixedSize(size, size)
        theme.changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _name: str) -> None:
        self.update()

    def set_icon(self, icon_name: str, color_key: str | None = None, tile_key: str | None = None) -> None:
        self._icon_name = icon_name
        if color_key is not None:
            self._color_key = color_key
        if tile_key is not None:
            self._tile_key = tile_key
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), self._radius, self._radius)
        painter.fillPath(path, self._theme.qcolor(self._tile_key))
        pixmap = icon_pixmap(self._icon_name, self._theme.color(self._color_key), self._icon_size)
        logical = pixmap.width() / 2.0
        target_x = (self.width() - logical) / 2.0
        target_y = (self.height() - logical) / 2.0
        painter.drawPixmap(int(target_x), int(target_y), pixmap)
        painter.end()


class Column(QVBoxLayout):
    """Vertical layout with spacing in one call."""

    def __init__(self, spacing: int = 12, margins: tuple[int, int, int, int] = (0, 0, 0, 0)) -> None:
        super().__init__()
        self.setSpacing(spacing)
        self.setContentsMargins(*margins)


def card(parent: QWidget | None = None, *, role: str = "card") -> QFrame:
    frame = QFrame(parent)
    frame.setProperty("role", role)
    return frame


class PageHeader(QWidget):
    def __init__(
        self,
        title: str,
        subtitle: str,
        theme: ThemeManager,
        actions: list[QWidget] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        text_col = QVBoxLayout()
        text_col.setSpacing(3)
        self.title_label = label(title, "h1")
        self.subtitle_label = label(subtitle, "muted", wrap=True)
        text_col.addWidget(self.title_label)
        text_col.addWidget(self.subtitle_label)
        row.addLayout(text_col, 1)
        if actions:
            for widget in actions:
                row.addWidget(widget, 0, Qt.AlignmentFlag.AlignTop)


class EmptyState(QWidget):
    def __init__(
        self,
        theme: ThemeManager,
        icon_name: str,
        title: str,
        description: str,
        action_text: str = "",
        on_action: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 36, 24, 36)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tile = IconTile(icon_name, theme, size=56, icon_size=26, radius=16)
        layout.addWidget(self.tile, 0, Qt.AlignmentFlag.AlignHCenter)
        self.title_label = label(title, "empty_title")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.title_label)
        self.desc_label = label(description, "empty_text", wrap=True)
        self.desc_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # A fixed wrap width gives Qt a deterministic height-for-width, so the
        # label is never clipped inside cards or scroll areas.
        self.desc_label.setFixedWidth(460)
        layout.addWidget(self.desc_label, 0, Qt.AlignmentFlag.AlignHCenter)
        self.action_button: QPushButton | None = None
        if action_text and on_action is not None:
            self.action_button = IconButton(action_text, "plus", theme, color_key="on_accent", variant="primary")
            self.action_button.setProperty("variant", "primary")
            self.action_button.clicked.connect(on_action)
            layout.addSpacing(4)
            layout.addWidget(self.action_button, 0, Qt.AlignmentFlag.AlignHCenter)


class SearchInput(QLineEdit):
    def __init__(self, theme: ThemeManager, placeholder: str = "Search…", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self.setObjectName("SearchInput")
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)
        self._icon = QLabel(self)
        self._icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._icon.setStyleSheet("background: transparent; border: none;")
        self._refresh_icon()
        theme.changed.connect(self._on_theme_changed)
        self.setMinimumWidth(220)

    def _on_theme_changed(self, _name: str) -> None:
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        self._icon.setPixmap(icon_pixmap("search", self._theme.color("text_faint"), 15))
        self._icon.adjustSize()
        self._icon.move(10, max(0, (self.height() - self._icon.height()) // 2))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._icon.move(10, max(0, (self.height() - self._icon.height()) // 2))


class ThumbnailWidget(QWidget):
    """Asynchronously loaded, rounded thumbnail with a graceful placeholder."""

    def __init__(
        self,
        service: ThumbnailService,
        theme: ThemeManager,
        width: int = 160,
        height: int = 90,
        *,
        radius: int = 10,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._theme = theme
        self._radius = radius
        self._icon_name = "film"
        self._cache_key: str | None = None
        self._pixmap: QPixmap | None = None
        self.setFixedSize(width, height)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        service.ready.connect(self._on_ready)
        theme.changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _name: str) -> None:
        self.update()

    def set_media(self, url: str, media_kind: str = "video") -> None:
        self._icon_name = kind_icon(media_kind)
        self._pixmap = None
        self._cache_key = None
        candidate = (url or "").strip()
        if candidate:
            key = self._service.request(candidate)
            if key is not None:
                self._cache_key = key
                cached = self._service.cached_path(key)
                if cached is not None:
                    self._load(cached)
        self.update()

    def clear(self) -> None:
        self._pixmap = None
        self._cache_key = None
        self.update()

    def _load(self, path) -> None:
        pixmap = QPixmap(str(path))
        if not pixmap.isNull():
            self._pixmap = pixmap
            self.update()

    def _on_ready(self, key: str, path: str) -> None:
        if key == self._cache_key:
            self._load(path)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        rect = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(rect, self._radius, self._radius)
        painter.setClipPath(clip)
        if self._pixmap is not None and not self._pixmap.isNull():
            # Cover-fit (crop centre) so thumbnails never look squashed.
            pw, ph = self._pixmap.width(), self._pixmap.height()
            target_ratio = rect.width() / max(1.0, rect.height())
            source_ratio = pw / max(1, ph)
            if source_ratio > target_ratio:
                crop_w = int(ph * target_ratio)
                source = QRectF((pw - crop_w) / 2.0, 0, crop_w, ph)
            else:
                crop_h = int(pw / target_ratio)
                source = QRectF(0, (ph - crop_h) / 2.0, pw, crop_h)
            painter.drawPixmap(rect, self._pixmap, source)
        else:
            painter.fillRect(rect, self._theme.qcolor("surface_alt"))
            gradient = self._theme.qcolor("accent")
            gradient.setAlpha(28)
            painter.fillRect(QRectF(0, 0, rect.width(), rect.height() * 0.45), gradient)
            size = max(20, min(42, int(min(rect.width(), rect.height()) * 0.36)))
            pixmap = icon_pixmap(self._icon_name, self._theme.color("text_faint"), size)
            logical = pixmap.width() / 2.0
            painter.drawPixmap(int((rect.width() - logical) / 2.0), int((rect.height() - logical) / 2.0), pixmap)
        # Subtle bottom scrim helps overlaid duration text stay readable.
        scrim = QColor(0, 0, 0, 0)
        scrim.setAlpha(70 if self._theme.is_dark else 50)
        painter.fillRect(QRectF(0, rect.height() - 18, rect.width(), 18), scrim)
        painter.end()


class Toast(QFrame):
    """Transient notification anchored to the top-right of the main window."""

    def __init__(self, theme: ThemeManager, parent: QWidget) -> None:
        super().__init__(parent)
        self._theme = theme
        self.setObjectName("Toast")
        self.setProperty("tone", "info")
        self.hide()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 11, 8, 11)
        layout.setSpacing(10)
        self._icon = QLabel()
        self._icon.setFixedSize(22, 22)
        layout.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignTop)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        self._title = QLabel()
        self._title.setObjectName("ToastTitle")
        self._message = QLabel()
        self._message.setObjectName("ToastMessage")
        self._message.setWordWrap(True)
        self._message.setMaximumWidth(340)
        text_col.addWidget(self._title)
        text_col.addWidget(self._message)
        layout.addLayout(text_col, 1)
        self._close = IconButton("", "x", theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Dismiss", parent=self)
        self._close.clicked.connect(self.hide)
        layout.addWidget(self._close, 0, Qt.AlignmentFlag.AlignTop)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.setMaximumWidth(430)

    def show_message(self, level: str, title: str, message: str, *, duration_ms: int = 5500) -> None:
        tone = {"success": "success", "error": "danger", "danger": "danger", "warning": "warning"}.get(level, "info")
        icon_name = {"success": "check_circle", "danger": "alert_circle", "warning": "alert", "info": "info"}.get(tone, "info")
        color_key = {"success": "success", "danger": "danger", "warning": "warning", "info": "accent"}.get(tone, "accent")
        self.setProperty("tone", tone)
        repolish(self)
        self._icon.setPixmap(icon_pixmap(icon_name, self._theme.color(color_key), 20))
        self._title.setText(title)
        self._message.setText(message)
        self._message.setVisible(bool(message))
        self.adjustSize()
        self.show()
        self.raise_()
        self._timer.start(max(1500, duration_ms))

    def reposition(self, parent_width: int, top: int = 74) -> None:
        self.adjustSize()
        self.move(max(16, parent_width - self.width() - 24), top)
