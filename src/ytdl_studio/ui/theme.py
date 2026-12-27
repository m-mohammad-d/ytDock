"""Theme tokens, stylesheet generation, and runtime theme switching.

A dark, low-glare theme is the default. Every colour lives in one of two
palettes so custom-drawn widgets (charts, thumbnails, badges) stay in sync with
the Qt stylesheet.
"""

from __future__ import annotations

import re
import string
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QWidget

DARK: dict[str, str] = {
    "window": "#101114",
    "window_alt": "#101114",
    "sidebar": "#17191E",
    "topbar": "#17191E",
    "surface": "#17191E",
    "surface_alt": "#1D2026",
    "surface_high": "#252932",
    "card": "#17191E",
    "card_hover": "#1D2026",
    "card_active": "#1A2540",
    "input_bg": "#1D2026",
    "input_border": "#292D35",
    "input_border_hover": "#34456A",
    "border": "#292D35",
    "border_soft": "#292D35",
    "text": "#F3F4F6",
    "text_muted": "#9CA3AF",
    "text_faint": "#9298A3",
    "accent": "#7C8CFF",
    "accent_hover": "#7B89FF",
    "accent_pressed": "#5563EB",
    "accent_soft": "rgba(102, 117, 255, 0.16)",
    "accent_soft_hover": "rgba(102, 117, 255, 0.24)",
    "on_accent": "#101114",
    "success": "#36C98F",
    "success_soft": "rgba(61, 220, 151, 0.14)",
    "warning": "#F2B84B",
    "warning_soft": "rgba(247, 185, 85, 0.14)",
    "danger": "#F16C72",
    "danger_hover": "#FF8999",
    "danger_soft": "rgba(255, 113, 133, 0.14)",
    "info": "#5BB8FF",
    "info_soft": "rgba(91, 184, 255, 0.14)",
    "purple": "#BE9BFF",
    "purple_soft": "rgba(190, 155, 255, 0.14)",
    "cyan": "#4ADEDE",
    "cyan_soft": "rgba(74, 222, 222, 0.14)",
    "pink": "#FF8FC7",
    "pink_soft": "rgba(255, 143, 199, 0.14)",
    "selection": "#22305A",
    "selection_text": "#FFFFFF",
    "scrollbar": "#2A3855",
    "scrollbar_hover": "#3B4D73",
    "shadow": "rgba(0, 0, 0, 0.35)",
    "hero_start": "#1B2550",
    "hero_end": "#141B31",
    "hero_border": "#2B3A6B",
    "overlay": "rgba(5, 8, 15, 0.72)",
    "chart_grid": "#1D2941",
}

LIGHT: dict[str, str] = {
    "window": "#F2F5FB",
    "window_alt": "#EEF2F9",
    "sidebar": "#FFFFFF",
    "topbar": "#FFFFFF",
    "surface": "#FFFFFF",
    "surface_alt": "#F1F4FA",
    "surface_high": "#E8EDF7",
    "card": "#FFFFFF",
    "card_hover": "#F6F8FD",
    "card_active": "#EEF2FF",
    "input_bg": "#FFFFFF",
    "input_border": "#D5DEED",
    "input_border_hover": "#B8C5DC",
    "border": "#DCE3F0",
    "border_soft": "#E8EDF6",
    "text": "#172033",
    "text_muted": "#5C6B86",
    "text_faint": "#8B98AF",
    "accent": "#4E5EE8",
    "accent_hover": "#6170F2",
    "accent_pressed": "#3F4ED3",
    "accent_soft": "rgba(78, 94, 232, 0.11)",
    "accent_soft_hover": "rgba(78, 94, 232, 0.18)",
    "on_accent": "#FFFFFF",
    "success": "#0F9D6E",
    "success_soft": "rgba(15, 157, 110, 0.11)",
    "warning": "#C77A12",
    "warning_soft": "rgba(199, 122, 18, 0.12)",
    "danger": "#DC3D55",
    "danger_hover": "#C82F47",
    "danger_soft": "rgba(220, 61, 85, 0.10)",
    "info": "#1F78D1",
    "info_soft": "rgba(31, 120, 209, 0.10)",
    "purple": "#7B4FE0",
    "purple_soft": "rgba(123, 79, 224, 0.10)",
    "cyan": "#0E9AA7",
    "cyan_soft": "rgba(14, 154, 167, 0.11)",
    "pink": "#D14C9A",
    "pink_soft": "rgba(209, 76, 154, 0.10)",
    "selection": "#DDE3FF",
    "selection_text": "#172033",
    "scrollbar": "#C7D1E2",
    "scrollbar_hover": "#A9B7CE",
    "shadow": "rgba(30, 45, 80, 0.12)",
    "hero_start": "#E7EBFF",
    "hero_end": "#F5F7FF",
    "hero_border": "#CFD8FF",
    "overlay": "rgba(20, 28, 48, 0.45)",
    "chart_grid": "#E4E9F3",
}

PALETTES: dict[str, dict[str, str]] = {"dark": DARK, "light": LIGHT}

_CSS_RGBA_RE = re.compile(r"rgba?\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)\s*(?:,\s*([0-9.]+)\s*)?\)", re.IGNORECASE)

_UI_FONT_CANDIDATES = (
    "Inter", "SF Pro Text", "Segoe UI Variable Text", "Segoe UI", "Helvetica Neue",
    "Noto Sans", "Cantarell", "Ubuntu", "DejaVu Sans",
)
_MONO_FONT_CANDIDATES = (
    "JetBrains Mono", "Cascadia Mono", "SF Mono", "Menlo", "Consolas", "Noto Sans Mono",
    "DejaVu Sans Mono", "Liberation Mono", "Courier New",
)


def pick_font_family(candidates: tuple[str, ...], fallback: str) -> str:
    families = set(QFontDatabase.families())
    for candidate in candidates:
        if candidate in families:
            return candidate
    return fallback


_QSS = string.Template(
    """
* {
    outline: 0;
}
QWidget {
    color: $text;
    font-size: 13px;
}
QMainWindow, QDialog {
    background: $window;
}
QWidget#Root, QWidget#PageScrollContent, QScrollArea#PageScroll > QWidget > QWidget {
    background: transparent;
}
QScrollArea, QAbstractScrollArea {
    border: none;
    background: transparent;
}

/* ------------------------------------------------------------------ sidebar */
QWidget#Sidebar {
    background: $sidebar;
    border-right: 1px solid $border_soft;
}
QLabel#BrandTitle {
    color: $text;
    font-size: 16px;
    font-weight: 700;
    letter-spacing: 0.2px;
}
QLabel#BrandSubtitle {
    color: $text_faint;
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.6px;
}
QLabel#SidebarSection {
    color: $text_faint;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1.2px;
    padding: 6px 12px 2px 12px;
}
QPushButton[variant="nav"] {
    background: transparent;
    border: none;
    border-radius: 9px;
    color: $text_muted;
    font-size: 13px;
    font-weight: 600;
    text-align: left;
    padding: 9px 12px;
}
QPushButton[variant="nav"]:hover {
    background: $surface_alt;
    color: $text;
}
QPushButton[variant="nav"]:checked {
    background: $accent_soft;
    color: $text;
}
QFrame#SidebarEngine {
    background: $surface;
    border: 1px solid $border_soft;
    border-radius: 12px;
}
QLabel#EngineDot {
    font-size: 14px;
}

/* ------------------------------------------------------------------- topbar */
QFrame#TopBar {
    background: $topbar;
    border-bottom: 1px solid $border_soft;
}
QLabel#PageTitle {
    font-size: 15px;
    font-weight: 700;
    color: $text;
}
QLabel#PageSubtitle {
    font-size: 11px;
    font-weight: 600;
    color: $text_faint;
    letter-spacing: 0.4px;
}
QLabel[role="pill"] {
    background: $surface;
    border: 1px solid $border_soft;
    border-radius: 11px;
    padding: 4px 10px;
    color: $text_muted;
    font-size: 11px;
    font-weight: 600;
}

/* ------------------------------------------------------------------- labels */
QLabel[role="h1"] { font-size: 26px; font-weight: 800; color: $text; }
QLabel[role="h2"] { font-size: 18px; font-weight: 700; color: $text; }
QLabel[role="h3"] { font-size: 14px; font-weight: 700; color: $text; }
QLabel[role="section"] {
    font-size: 15px; font-weight: 600; color: $text;
}
QLabel[role="danger"] { color: $danger; }
QLabel[role="success"] { color: $success; }
QFrame#TaskPanel:focus { border-color: $accent; }
QLabel[role="muted"] { color: $text_muted; font-size: 12px; }
QLabel[role="faint"] { color: $text_faint; font-size: 12px; }
QLabel[role="caption"] { color: $text_muted; font-size: 11px; font-weight: 600; }
QLabel[role="stat_value"] { font-size: 25px; font-weight: 800; color: $text; }
QLabel[role="stat_label"] { font-size: 12px; font-weight: 600; color: $text_muted; }
QLabel[role="hero_title"] { font-size: 22px; font-weight: 800; color: $text; }
QLabel[role="hero_text"] { font-size: 13px; color: $text_muted; }
QLabel[role="field_label"] { font-size: 12px; font-weight: 600; color: $text_muted; }
QLabel[role="mono"] { font-family: "$mono"; font-size: 12px; color: $text; }
QLabel[role="code_hint"] {
    font-family: "$mono"; font-size: 11px; color: $text_faint;
}
QLabel[role="empty_title"] { font-size: 16px; font-weight: 700; color: $text; }
QLabel[role="empty_text"] { font-size: 13px; color: $text_muted; }
QLabel[role="brand_icon"] { color: $on_accent; font-size: 17px; font-weight: 800; }

/* ------------------------------------------------------------------ badges */
QLabel[role="badge"] {
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}
QLabel[role="badge"][tone="accent"] { background: $accent_soft; color: $accent; }
QLabel[role="badge"][tone="success"] { background: $success_soft; color: $success; }
QLabel[role="badge"][tone="warning"] { background: $warning_soft; color: $warning; }
QLabel[role="badge"][tone="danger"] { background: $danger_soft; color: $danger; }
QLabel[role="badge"][tone="info"] { background: $info_soft; color: $info; }
QLabel[role="badge"][tone="purple"] { background: $purple_soft; color: $purple; }
QLabel[role="badge"][tone="cyan"] { background: $cyan_soft; color: $cyan; }
QLabel[role="badge"][tone="pink"] { background: $pink_soft; color: $pink; }
QLabel[role="badge"][tone="muted"] { background: $surface_alt; color: $text_muted; }
QLabel[role="badge"][tone="solid"] { background: $accent; color: $on_accent; }

/* ------------------------------------------------------------------- cards */
QFrame[role="card"] {
    background: $card;
    border: 1px solid $border_soft;
    border-radius: 14px;
}
QFrame[role="card_hover"] {
    background: $card;
    border: 1px solid $border_soft;
    border-radius: 14px;
}
QFrame[role="card_hover"]:hover {
    background: $card_hover;
    border-color: $border;
}
QFrame[role="panel"] {
    background: $surface;
    border: 1px solid $border_soft;
    border-radius: 12px;
}
QFrame[role="hero"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 $hero_start, stop:1 $hero_end);
    border: 1px solid $hero_border;
    border-radius: 16px;
}
QFrame[role="banner"] {
    background: $surface;
    border: 1px solid $border_soft;
    border-radius: 12px;
}
QFrame[role="banner"][tone="warning"] { background: $warning_soft; border-color: $warning_soft; }
QFrame[role="banner"][tone="danger"] { background: $danger_soft; border-color: $danger_soft; }
QFrame[role="banner"][tone="info"] { background: $info_soft; border-color: $info_soft; }
QFrame[role="banner"][tone="success"] { background: $success_soft; border-color: $success_soft; }
QFrame[role="banner"][tone="accent"] { background: $accent_soft; border-color: $accent_soft; }
QFrame[role="divider"] { background: $border_soft; border: none; max-height: 1px; min-height: 1px; }
QFrame[role="icon_tile"] {
    background: $accent_soft;
    border: none;
    border-radius: 11px;
}
QFrame[role="stat_accent"] { background: $accent; border: none; border-radius: 3px; }
QFrame[role="stat_success"] { background: $success; border: none; border-radius: 3px; }
QFrame[role="stat_warning"] { background: $warning; border: none; border-radius: 3px; }
QFrame[role="stat_danger"] { background: $danger; border: none; border-radius: 3px; }

/* ----------------------------------------------------------------- buttons */
QPushButton {
    background: $surface_alt;
    color: $text;
    border: 1px solid $border;
    border-radius: 9px;
    padding: 7px 14px;
    font-size: 13px;
    font-weight: 600;
    min-height: 18px;
}
QPushButton:hover { background: $surface_high; border-color: $input_border_hover; }
QPushButton:pressed { background: $surface_high; }
QPushButton:disabled { color: $text_faint; background: $surface; border-color: $border_soft; }
QPushButton:focus { border-color: $accent; }

QPushButton[variant="primary"] {
    background: $accent;
    color: $on_accent;
    border: 1px solid $accent;
}
QPushButton[variant="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[variant="primary"]:pressed { background: $accent_pressed; }
QPushButton[variant="primary"]:disabled { background: $surface_alt; color: $text_faint; border-color: $border_soft; }

QPushButton[variant="danger"] {
    background: $danger_soft;
    color: $danger;
    border: 1px solid $danger_soft;
}
QPushButton[variant="danger"]:hover { background: $danger; color: #FFFFFF; border-color: $danger; }
QPushButton[variant="danger"]:disabled { background: $surface; color: $text_faint; border-color: $border_soft; }

QPushButton[variant="ghost"] {
    background: transparent;
    border: 1px solid transparent;
    color: $text_muted;
}
QPushButton[variant="ghost"]:hover { background: $surface_alt; color: $text; }
QPushButton[variant="ghost"]:checked { background: $accent_soft; color: $accent; }
QPushButton[variant="ghost"]:disabled { color: $text_faint; background: transparent; }

QPushButton[variant="link"] {
    background: transparent;
    border: none;
    color: $accent;
    padding: 2px 4px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[variant="link"]:hover { color: $accent_hover; text-decoration: underline; }

QPushButton[variant="chip"] {
    background: $surface_alt;
    border: 1px solid $border;
    border-radius: 14px;
    padding: 5px 12px;
    font-size: 12px;
    color: $text_muted;
}
QPushButton[variant="chip"]:hover { background: $surface_high; color: $text; }
QPushButton[variant="chip"]:checked {
    background: $accent_soft; border-color: $accent; color: $accent;
}

QPushButton[variant="seg"] {
    background: $surface_alt;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 600;
    color: $text_muted;
}
QPushButton[variant="seg"]:hover { color: $text; background: $surface_high; }
QPushButton[variant="seg"]:checked { background: $accent; border-color: $accent; color: $on_accent; }

QPushButton[variant="quality"] {
    background: $surface_alt;
    border: 1px solid $border;
    border-radius: 10px;
    padding: 8px 10px;
    min-height: 24px;
    font-size: 12px;
    font-weight: 600;
    color: $text_muted;
}
QPushButton[variant="quality"]:hover { background: $surface_high; color: $text; border-color: $input_border_hover; }
QPushButton[variant="quality"]:checked {
    background: $accent_soft;
    border-color: $accent;
    color: $accent;
}
QPushButton[variant="quality"]:disabled { color: $text_faint; background: $surface; border-color: $border_soft; }

QPushButton[variant="collapse"] {
    background: $surface_alt;
    border: 1px solid $border_soft;
    border-radius: 10px;
    padding: 8px 12px;
    text-align: left;
    color: $text;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[variant="collapse"]:hover { background: $surface_high; border-color: $border; }
QPushButton[variant="collapse"]:checked { background: $accent_soft; border-color: $accent; color: $text; }
QPushButton[variant="collapse"]:disabled { color: $text_faint; background: $surface; border-color: $border_soft; }

QPushButton[variant="icon"] {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px;
    min-height: 0;
    min-width: 0;
}
QPushButton[variant="icon"]:hover { background: $surface_alt; border-color: $border_soft; }
QPushButton[variant="icon"]:pressed { background: $accent_soft; }
QPushButton[variant="icon"]:disabled { background: transparent; }

QPushButton[variant="icon_danger"] {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px;
    min-height: 0;
    min-width: 0;
}
QPushButton[variant="icon_danger"]:hover { background: $danger_soft; border-color: $danger_soft; }

QToolButton {
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 5px;
    color: $text_muted;
}
QToolButton:hover { background: $surface_alt; color: $text; }

/* ------------------------------------------------------------------ inputs */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: $input_bg;
    color: $text;
    border: 1px solid $input_border;
    border-radius: 9px;
    padding: 6px 10px;
    selection-background-color: $selection;
    selection-color: $selection_text;
    font-size: 13px;
}
QLineEdit { min-height: 20px; }
QLineEdit:hover, QPlainTextEdit:hover, QTextEdit:hover, QSpinBox:hover, QComboBox:hover {
    border-color: $input_border_hover;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: $accent;
}
QLineEdit:disabled, QPlainTextEdit:disabled, QSpinBox:disabled, QComboBox:disabled {
    color: $text_faint;
    background: $surface;
    border-color: $border_soft;
}
QLineEdit[invalid="true"], QPlainTextEdit[invalid="true"] { border-color: $danger; }
QLineEdit[mono="true"], QPlainTextEdit[mono="true"], QTextEdit[mono="true"] {
    font-family: "$mono";
    font-size: 12px;
}
QLineEdit#SearchInput {
    padding-left: 32px;
}
QLineEdit#CliInput {
    font-family: "$mono";
    font-size: 13px;
    padding: 10px 12px;
    min-height: 22px;
}
QPlainTextEdit#Console {
    font-family: "$mono";
    font-size: 12px;
    background: $input_bg;
    border: 1px solid $border_soft;
    border-radius: 10px;
    padding: 8px;
}
QLabel#PreviewCode {
    font-family: "$mono";
    font-size: 12px;
    color: $text;
    background: $input_bg;
    border: 1px solid $border_soft;
    border-radius: 9px;
    padding: 9px 11px;
}

QComboBox { padding-right: 28px; }
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 26px;
    border: none;
    background: transparent;
}
QComboBox::down-arrow {
    image: url("$asset_chevron_down");
    width: 12px;
    height: 12px;
}
QComboBox QAbstractItemView {
    background: $surface;
    color: $text;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 4px;
    selection-background-color: $accent_soft;
    selection-color: $text;
    outline: 0;
}
QComboBox QAbstractItemView::item {
    min-height: 26px;
    padding: 4px 8px;
    border-radius: 6px;
}

QSpinBox, QDoubleSpinBox { padding-right: 24px; }
QSpinBox::up-button, QDoubleSpinBox::up-button {
    subcontrol-origin: border; subcontrol-position: top right;
    width: 22px; border: none; background: transparent; margin-top: 2px;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin: border; subcontrol-position: bottom right;
    width: 22px; border: none; background: transparent; margin-bottom: 2px;
}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {
    image: url("$asset_chevron_up"); width: 9px; height: 9px;
}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {
    image: url("$asset_chevron_down"); width: 9px; height: 9px;
}

QCheckBox {
    spacing: 8px;
    color: $text;
    font-size: 13px;
}
QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1px solid $input_border_hover;
    background: $input_bg;
}
QCheckBox::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked {
    background: $accent;
    border-color: $accent;
    image: url("$asset_check");
    width: 17px;
    height: 17px;
}
QCheckBox::indicator:disabled {
    background: $surface; border-color: $border_soft;
}
QCheckBox:disabled { color: $text_faint; }

QSlider::groove:horizontal { height: 4px; background: $surface_high; border-radius: 2px; }
QSlider::sub-page:horizontal { background: $accent; border-radius: 2px; }
QSlider::handle:horizontal {
    background: $text; width: 14px; height: 14px; margin: -6px 0; border-radius: 7px;
    border: 2px solid $accent;
}

/* -------------------------------------------------------------- progress */
QProgressBar {
    background: $surface_alt;
    border: none;
    border-radius: 4px;
    min-height: 7px;
    max-height: 7px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk {
    background: $accent;
    border-radius: 4px;
}
QProgressBar[variant="success"]::chunk { background: $success; }
QProgressBar[variant="warning"]::chunk { background: $warning; }
QProgressBar[variant="danger"]::chunk { background: $danger; }
QProgressBar[variant="purple"]::chunk { background: $purple; }

/* ---------------------------------------------------------------- tables */
QTableWidget, QTableView {
    background: transparent;
    alternate-background-color: transparent;
    border: none;
    gridline-color: transparent;
    selection-background-color: $accent_soft;
    selection-color: $text;
    font-size: 13px;
}
QTableWidget::item, QTableView::item {
    padding: 7px 8px;
    border: none;
    border-bottom: 1px solid $border_soft;
    color: $text;
}
QTableWidget::item:selected, QTableView::item:selected {
    background: $accent_soft;
    color: $text;
}
QTableWidget::item:hover, QTableView::item:hover { background: $card_hover; }
QHeaderView { background: transparent; border: none; }
QHeaderView::section {
    background: transparent;
    color: $text_faint;
    border: none;
    border-bottom: 1px solid $border_soft;
    padding: 8px 8px;
    font-size: 11px;
    font-weight: 700;
}
QHeaderView::section:hover { color: $text_muted; }
QTableCornerButton::section { background: transparent; border: none; }

/* ------------------------------------------------------------------- lists */
QListWidget, QListView {
    background: transparent;
    border: none;
    outline: 0;
    color: $text;
}
QListWidget::item, QListView::item { border-radius: 10px; }
QListWidget::item:hover { background: $surface_alt; }
QListWidget::item:selected { background: $accent_soft; color: $text; }

/* -------------------------------------------------------------------- tabs */
QTabWidget::pane { border: none; background: transparent; top: -1px; }
QTabBar { background: transparent; qproperty-drawBase: 0; }
QTabBar::tab {
    background: transparent;
    color: $text_muted;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 9px 14px;
    margin-right: 4px;
    font-size: 13px;
    font-weight: 600;
}
QTabBar::tab:hover { color: $text; }
QTabBar::tab:selected { color: $text; border-bottom: 2px solid $accent; }

/* ---------------------------------------------------------------- scrollbars */
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px 1px; }
QScrollBar::handle:vertical { background: $scrollbar; min-height: 30px; border-radius: 4px; }
QScrollBar::handle:vertical:hover { background: $scrollbar_hover; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 1px 2px; }
QScrollBar::handle:horizontal { background: $scrollbar; min-width: 30px; border-radius: 4px; }
QScrollBar::handle:horizontal:hover { background: $scrollbar_hover; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; background: none; border: none; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

/* ------------------------------------------------------------------ menus */
QMenu {
    background: $surface;
    color: $text;
    border: 1px solid $border;
    border-radius: 9px;
    padding: 5px;
}
QMenu::item {
    padding: 6px 22px 6px 12px;
    border-radius: 6px;
    color: $text;
}
QMenu::item:selected { background: $accent_soft; }
QMenu::item:disabled { color: $text_faint; }
QMenu::separator { height: 1px; background: $border_soft; margin: 4px 8px; }

QToolTip {
    background: $surface_high;
    color: $text;
    border: 1px solid $border;
    padding: 5px 8px;
    border-radius: 6px;
    font-size: 12px;
}

/* ----------------------------------------------------------------- dialogs */
QDialog { background: $window; }
QFrame#DialogHeader { background: $surface; border-bottom: 1px solid $border_soft; }
QFrame#Toast {
    background: $surface_high;
    border: 1px solid $border;
    border-radius: 12px;
}
QFrame#Toast[tone="success"] { border-color: $success; }
QFrame#Toast[tone="error"] { border-color: $danger; }
QFrame#Toast[tone="warning"] { border-color: $warning; }
QFrame#Toast[tone="info"] { border-color: $accent; }
QFrame#GlobalSearch { background: transparent; border: none; }

QLabel#ToastTitle { font-size: 13px; font-weight: 700; color: $text; }
QLabel#ToastMessage { font-size: 12px; color: $text_muted; }
QFrame#ActionBar {
    background: $topbar;
    border-top: 1px solid $border_soft;
}

QSplitter::handle { background: transparent; }
QStatusBar { background: $topbar; color: $text_muted; border-top: 1px solid $border_soft; }
QStatusBar::item { border: none; }
QMenuBar { background: $topbar; color: $text; }
"""
)


class ThemeManager(QObject):
    """Owns the active palette, application font, and stylesheet."""

    changed = Signal(str)          # "dark" | "light"

    def __init__(self, app: QApplication, mode: str = "dark", cache_dir: Path | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._app = app
        self._mode = mode if mode in {"dark", "light", "system"} else "dark"
        self._active = "dark"
        self._cache_dir = cache_dir or Path.home() / ".cache" / "ytdl-studio" / "ui"
        self.ui_family = pick_font_family(_UI_FONT_CANDIDATES, app.font().family())
        self.mono_family = pick_font_family(_MONO_FONT_CANDIDATES, "monospace")
        self._asset_dir = self._cache_dir / "theme-assets"
        self._apply_font()
        try:
            hints = QGuiApplication.styleHints()
            scheme_signal = getattr(hints, "colorSchemeChanged", None)
            if scheme_signal is not None:
                scheme_signal.connect(lambda *_: self._on_system_scheme_changed())
        except (AttributeError, RuntimeError):
            self._mode = "dark" if self._mode == "system" else self._mode
        self._active = self._resolve(self._mode)
        self._install()

    # ------------------------------------------------------------------ state
    @property
    def mode(self) -> str:
        return self._mode

    @property
    def name(self) -> str:
        return self._active

    @property
    def palette(self) -> dict[str, str]:
        return PALETTES[self._active]

    @property
    def is_dark(self) -> bool:
        return self._active == "dark"

    def color(self, key: str) -> str:
        return self.palette.get(key, "#000000")

    def qcolor(self, key: str, alpha: int | None = None) -> QColor:
        """Parse a palette entry (hex or CSS ``rgba()``) into a QColor."""

        raw = self.color(key).strip()
        color = QColor(raw)
        if not color.isValid():
            match = _CSS_RGBA_RE.match(raw)
            if match:
                try:
                    r, g, b = (int(float(match.group(i))) for i in (1, 2, 3))
                    a = float(match.group(4)) if match.group(4) is not None else 1.0
                    if a <= 1.0:
                        a *= 255.0
                    color = QColor(r, g, b, max(0, min(255, round(a))))
                except (TypeError, ValueError):
                    color = QColor()
        if not color.isValid():
            color = QColor("#000000")
        if alpha is not None:
            color.setAlpha(max(0, min(255, int(alpha))))
        return color

    @property
    def font_family(self) -> str:
        return self.ui_family

    def mono_font(self, point_size: int = 10) -> QFont:
        font = QFont(self.mono_family, point_size)
        font.setStyleHint(QFont.StyleHint.Monospace)
        return font

    def ui_font(self, point_size: int = 10, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
        font = QFont(self.ui_family, point_size)
        font.setWeight(weight)
        return font

    def set_mode(self, mode: str) -> None:
        if mode not in {"dark", "light", "system"}:
            mode = "dark"
        if mode == self._mode and mode != "system":
            return
        self._mode = mode
        resolved = self._resolve(mode)
        if resolved == self._active:
            return
        self._active = resolved
        self._install()
        self.changed.emit(self._active)

    def toggle(self) -> str:
        new_mode = "light" if self._active == "dark" else "dark"
        self.set_mode(new_mode)
        return new_mode

    def _resolve(self, mode: str) -> str:
        if mode in {"dark", "light"}:
            return mode
        try:
            scheme = QGuiApplication.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Light:
                return "light"
            if scheme == Qt.ColorScheme.Dark:
                return "dark"
        except (AttributeError, RuntimeError):
            return "dark"
        # System mode on platforms without a usable signal: follow the OS hint
        # available in Qt, defaulting to dark for this dark-first application.
        try:
            window = self._app.palette().color(QPalette.ColorRole.Window)
            return "light" if window.lightness() > 140 else "dark"
        except RuntimeError:
            return "dark"

    def _on_system_scheme_changed(self, *_: object) -> None:
        if self._mode != "system":
            return
        resolved = self._resolve("system")
        if resolved != self._active:
            self._active = resolved
            self._install()
            self.changed.emit(self._active)

    # ------------------------------------------------------------------ styling
    def _apply_font(self) -> None:
        font = QFont(self.ui_family, 10)
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        self._app.setFont(font)

    def _install(self) -> None:
        self._asset_dir.mkdir(parents=True, exist_ok=True)
        palette = self.palette
        chevron_down = self._write_asset(
            f"chevron-down-{self._active}.svg",
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            f'stroke="{palette["text_muted"]}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="M6 9.5l6 6 6-6"/></svg>',
        )
        chevron_up = self._write_asset(
            f"chevron-up-{self._active}.svg",
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            f'stroke="{palette["text_muted"]}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="M6 14.5l6-6 6 6"/></svg>',
        )
        check = self._write_asset(
            f"check-{self._active}.svg",
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            f'stroke="{palette["on_accent"]}" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
        )
        values = {
            **palette,
            "mono": self.mono_family,
            "asset_chevron_down": chevron_down.as_posix(),
            "asset_chevron_up": chevron_up.as_posix(),
            "asset_check": check.as_posix(),
        }
        stylesheet = _QSS.safe_substitute(values)
        self._app.setStyleSheet(stylesheet)
        # Keep the native palette aligned so native dialogs, menus, and
        # placeholder text use matching colours.
        qpalette = QPalette()
        qpalette.setColor(QPalette.ColorRole.Window, QColor(palette["window"]))
        qpalette.setColor(QPalette.ColorRole.WindowText, QColor(palette["text"]))
        qpalette.setColor(QPalette.ColorRole.Base, QColor(palette["input_bg"]))
        qpalette.setColor(QPalette.ColorRole.AlternateBase, QColor(palette["surface_alt"]))
        qpalette.setColor(QPalette.ColorRole.Text, QColor(palette["text"]))
        qpalette.setColor(QPalette.ColorRole.Button, QColor(palette["surface_alt"]))
        qpalette.setColor(QPalette.ColorRole.ButtonText, QColor(palette["text"]))
        qpalette.setColor(QPalette.ColorRole.Highlight, QColor(palette["accent"]))
        qpalette.setColor(QPalette.ColorRole.HighlightedText, QColor(palette["on_accent"]))
        qpalette.setColor(QPalette.ColorRole.PlaceholderText, QColor(palette["text_faint"]))
        qpalette.setColor(QPalette.ColorRole.ToolTipBase, QColor(palette["surface_high"]))
        qpalette.setColor(QPalette.ColorRole.ToolTipText, QColor(palette["text"]))
        qpalette.setColor(QPalette.ColorRole.Link, QColor(palette["accent"]))
        self._app.setPalette(qpalette)

    def _write_asset(self, filename: str, content: str) -> Path:
        path = self._asset_dir / filename
        try:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                path.write_text(content, encoding="utf-8")
        except OSError:
            pass
        return path


def repolish(widget: QWidget) -> None:
    """Re-evaluate dynamic-property selectors after changing a property."""

    style = widget.style()
    if style is None:
        return
    style.unpolish(widget)
    style.polish(widget)
    widget.update()
