"""Advanced Options page: structured global yt-dlp options + live CLI reference."""

from __future__ import annotations

import copy
from collections import Counter

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.core.exceptions import ValidationError
from ytdl_studio.engine.options import (
    ADVANCED_SPECS,
    CATEGORY_DESCRIPTIONS,
    CATEGORY_ORDER,
    SECRET_FLAGS,
    SPECS_BY_KEY,
    OptionSpec,
    build_advanced_args,
    clean_advanced_values,
    normalize_advanced_value,
    specs_for_category,
    validate_advanced_values,
)
from ytdl_studio.engine.version_manager import HelpOption
from ytdl_studio.ui.components.common import (
    Badge,
    IconButton,
    IconTile,
    PageHeader,
    SearchInput,
    card,
    label,
)
from ytdl_studio.ui.desktop import copy_to_clipboard
from ytdl_studio.ui.theme import ThemeManager, repolish
from ytdl_studio.utils.redaction import (
    format_command,
    is_sensitive_argument_token,
)
from ytdl_studio.utils.validation import parse_argument_string

_ALL_CATEGORIES = "All categories"
_MASK_FLAGS = SECRET_FLAGS | {"--add-headers", "--extractor-args"}


class OptionRow(QFrame):
    """One advanced option: label, flag, description, and a typed editor."""

    changed = Signal(str, object)

    def __init__(self, spec: OptionSpec, value: object, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.spec = spec
        self._theme = theme
        self._updating = True
        self._inputs: list[QWidget] = []
        self.setProperty("role", "panel")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)

        row = QHBoxLayout(self)
        row.setContentsMargins(13, 11, 13, 11)
        row.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(7)
        title = label(spec.label, "h3", wrap=True)
        title_row.addWidget(title, 0, Qt.AlignmentFlag.AlignTop)
        flag = label(spec.flag + (" …" if spec.kind not in {"bool"} else ""), "code_hint")
        flag.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        title_row.addWidget(flag, 0, Qt.AlignmentFlag.AlignTop)
        if spec.memory_only:
            title_row.addWidget(Badge("Session only", "warning"), 0, Qt.AlignmentFlag.AlignTop)
        elif spec.secret:
            title_row.addWidget(Badge("Masked", "muted"), 0, Qt.AlignmentFlag.AlignTop)
        title_row.addStretch(1)
        left.addLayout(title_row)
        if spec.help:
            help_label = label(spec.help, "faint", wrap=True)
            left.addWidget(help_label)
        if spec.conflicts:
            conflict_names = ", ".join(SPECS_BY_KEY[c].label if c in SPECS_BY_KEY else c for c in spec.conflicts)
            left.addWidget(label(f"Conflicts with: {conflict_names}", "faint", wrap=True))
        row.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(3)
        right.setContentsMargins(0, 0, 0, 0)
        self._build_editor(right)
        self._error_label = QLabel("")
        self._error_label.setWordWrap(True)
        self._error_label.setStyleSheet(f"color: {theme.color('danger')}; font-size: 11px; background: transparent;")
        self._error_label.hide()
        right.addWidget(self._error_label)
        editor_holder = QWidget()
        editor_holder.setFixedWidth(292)
        editor_holder.setLayout(right)
        row.addWidget(editor_holder, 0, Qt.AlignmentFlag.AlignTop)

        self._set_value(value)
        self._updating = False

    # ------------------------------------------------------------------ editors
    def _build_editor(self, layout: QVBoxLayout) -> None:
        spec = self.spec
        kind = spec.kind
        if kind == "bool":
            self._check = QCheckBox("Enable this option")
            self._check.toggled.connect(self._emit)
            layout.addWidget(self._check)
            self._inputs.append(self._check)
        elif kind == "choice":
            self._combo = QComboBox()
            self._combo.addItem("Not set", "")
            for choice in spec.choices:
                self._combo.addItem(choice, choice)
            self._combo.currentIndexChanged.connect(self._emit)
            layout.addWidget(self._combo)
            self._inputs.append(self._combo)
        elif kind == "multi":
            self._text = QPlainTextEdit()
            self._text.setPlaceholderText(spec.placeholder or "One value per line")
            self._text.setProperty("mono", "true")
            self._text.setFixedHeight(64)
            self._text.setTabChangesFocus(True)
            self._text.textChanged.connect(self._emit)
            layout.addWidget(self._text)
            self._inputs.append(self._text)
        else:
            line = QLineEdit()
            line.setPlaceholderText(
                spec.placeholder
                or ("Stored for this session only" if spec.memory_only else "Leave empty to disable")
            )
            if kind == "secret":
                line.setEchoMode(QLineEdit.EchoMode.Password)
            if kind == "int":
                line.setPlaceholderText("Whole number")
            line.textChanged.connect(self._emit)
            layout.addWidget(line)
            self._inputs.append(line)
            self._line = line
            if kind == "secret":
                holder = QHBoxLayout()
                holder.setContentsMargins(0, 0, 0, 0)
                holder.setSpacing(6)
                layout.removeWidget(line)
                holder.addWidget(line, 1)
                self._reveal = IconButton("", "eye", self._theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Show or hide value")
                self._reveal.setFixedSize(30, 30)
                self._reveal.setCheckable(True)
                self._reveal.toggled.connect(self._toggle_reveal)
                holder.addWidget(self._reveal)
                layout.insertLayout(0, holder)
            elif kind == "path":
                holder = QHBoxLayout()
                holder.setContentsMargins(0, 0, 0, 0)
                holder.setSpacing(6)
                layout.removeWidget(line)
                holder.addWidget(line, 1)
                browse = IconButton("", "folder", self._theme, color_key="text", variant="icon", icon_only=True, tooltip="Browse for a file")
                browse.setFixedSize(30, 30)
                browse.clicked.connect(self._browse_path)
                holder.addWidget(browse)
                layout.insertLayout(0, holder)
        if spec.kind == "multi":
            self._text.setPlaceholderText(spec.placeholder or "One value per line")

    def _toggle_reveal(self, shown: bool) -> None:
        self._line.setEchoMode(QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password)

    def _browse_path(self) -> None:
        start = self._line.text().strip()
        chosen, _filter = QFileDialog.getOpenFileName(self, f"Select {self.spec.label}", start, "All files (*)")
        if chosen:
            self._line.setText(chosen)

    # -------------------------------------------------------------------- value
    def _set_value(self, value: object) -> None:
        kind = self.spec.kind
        if kind == "bool":
            self._check.setChecked(bool(value))
        elif kind == "choice":
            index = self._combo.findData(str(value or ""))
            self._combo.setCurrentIndex(index if index >= 0 else 0)
        elif kind == "multi":
            items = value if isinstance(value, (list, tuple)) else ([value] if value else [])
            self._text.setPlainText("\n".join(str(item) for item in items))
        else:
            self._line.setText("" if value is None else str(value))

    def current_value(self) -> object:
        kind = self.spec.kind
        if kind == "bool":
            return self._check.isChecked()
        if kind == "choice":
            return str(self._combo.currentData() or "")
        if kind == "multi":
            return [line.strip() for line in self._text.toPlainText().splitlines() if line.strip()]
        return self._line.text().strip()

    def _emit(self, *_args) -> None:
        if self._updating:
            return
        self.changed.emit(self.spec.key, self.current_value())

    def set_invalid(self, invalid: bool, message: str = "") -> None:
        for widget in self._inputs:
            current = widget.property("invalid")
            desired = "true" if invalid else "false"
            if current != desired:
                widget.setProperty("invalid", desired)
                repolish(widget)
        self._error_label.setText(message)
        self._error_label.setVisible(bool(message))


class AdvancedOptionsPage(QWidget):
    open_cli_requested = Signal(str)

    def __init__(self, app: ApplicationContext, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._app = app
        self._theme = theme
        self._rows: dict[str, OptionRow] = {}
        self._errors: dict[str, str] = {}
        self._baseline: dict[str, object] = {}
        self._pending: dict[str, object] = {}
        self._saved_extra = ""
        self._global_error = ""
        self._rebuilding = False
        self._ref_options: list[HelpOption] = []
        self._ref_signature: tuple[str, ...] = ()
        self._ref_timer = QTimer(self)
        self._ref_timer.setSingleShot(True)
        self._ref_timer.setInterval(140)
        self._ref_timer.timeout.connect(self._refresh_reference_table)
        self._ref_initialized = False
        self._build()
        self._reload_from_settings()
        self._connect()
        self._reload_reference(force=True)
        self._after_state_change(update_preview=False)
        self._rebuild_form()

    # ===================================================================== build
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 16)
        outer.setSpacing(12)

        outer.addWidget(PageHeader(
            "Advanced Options",
            "Global yt-dlp options applied to every structured download and metadata check, plus the complete CLI reference for the installed yt-dlp.",
            self._theme,
        ))

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        outer.addWidget(self.tabs, 1)

        self.tabs.addTab(self._build_structured_tab(), "Structured options")
        self.tabs.addTab(self._build_reference_tab(), "CLI reference")
        self.tabs.currentChanged.connect(self._on_tab_changed)

        outer.addWidget(self._build_dock())

    def _build_structured_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(10)

        banner = QFrame()
        banner.setProperty("role", "banner")
        banner.setProperty("tone", "accent")
        bl = QHBoxLayout(banner)
        bl.setContentsMargins(12, 9, 12, 9)
        bl.setSpacing(10)
        bl.addWidget(IconTile("info", self._theme, color_key="accent", tile_key="accent_soft", size=30, icon_size=15), 0, Qt.AlignmentFlag.AlignVCenter)
        banner_text = label(
            "Saved to your local database and applied to every structured download. Passwords, proxy credentials, custom headers, netrc commands and API keys are kept in memory for this session only — they are never written to disk and are masked in previews and logs.",
            "muted", wrap=True,
        )
        bl.addWidget(banner_text, 1)
        layout.addWidget(banner)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self.search_input = SearchInput(self._theme, "Search options by name, flag, or description…")
        self.search_input.textChanged.connect(self._on_search_changed)
        search_row.addWidget(self.search_input, 1)
        self.search_count = label("", "faint")
        search_row.addWidget(self.search_count)
        layout.addLayout(search_row)

        split = QHBoxLayout()
        split.setSpacing(12)

        self.category_list = QListWidget()
        self.category_list.setObjectName("CategoryList")
        self.category_list.setFixedWidth(216)
        self.category_list.setFrameShape(QFrame.Shape.NoFrame)
        self.category_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.category_list.currentRowChanged.connect(self._on_category_changed)
        split.addWidget(self.category_list)

        right = QVBoxLayout()
        right.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.cat_title = label("", "h2")
        self.cat_desc = label("", "faint", wrap=True)
        title_col.addWidget(self.cat_title)
        title_col.addWidget(self.cat_desc)
        head.addLayout(title_col, 1)
        self.reset_category_button = IconButton("Clear category", "rotate", self._theme, color_key="text_muted", variant="ghost", size=14)
        self.reset_category_button.clicked.connect(self._reset_category)
        head.addWidget(self.reset_category_button, 0, Qt.AlignmentFlag.AlignTop)
        right.addLayout(head)

        self.form_scroll = QScrollArea()
        self.form_scroll.setWidgetResizable(True)
        self.form_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.form_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.form_content = QWidget()
        self.form_content.setObjectName("PageScrollContent")
        self.form_layout = QVBoxLayout(self.form_content)
        self.form_layout.setContentsMargins(0, 2, 8, 12)
        self.form_layout.setSpacing(8)
        self.form_scroll.setWidget(self.form_content)
        right.addWidget(self.form_scroll, 1)
        split.addLayout(right, 1)
        layout.addLayout(split, 1)
        return tab

    def _build_reference_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.ref_search = SearchInput(self._theme, "Search every yt-dlp flag…")
        self.ref_search.textChanged.connect(lambda _t: self._ref_timer.start())
        top.addWidget(self.ref_search, 1)
        self.ref_category = QComboBox()
        self.ref_category.addItem(_ALL_CATEGORIES, "")
        self.ref_category.currentIndexChanged.connect(lambda _i: self._ref_timer.start())
        top.addWidget(self.ref_category)
        self.ref_insert_button = IconButton("Insert in CLI Console", "terminal", self._theme, color_key="accent", variant="secondary", size=14)
        self.ref_insert_button.setEnabled(False)
        self.ref_insert_button.clicked.connect(self._insert_selected_reference)
        top.addWidget(self.ref_insert_button)
        self.ref_copy_button = IconButton("", "copy", self._theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Copy selected flag")
        self.ref_copy_button.setEnabled(False)
        self.ref_copy_button.clicked.connect(self._copy_selected_reference)
        top.addWidget(self.ref_copy_button)
        self.ref_refresh_button = IconButton("", "refresh", self._theme, color_key="text_muted", variant="icon", icon_only=True, tooltip="Re-read yt-dlp --help")
        self.ref_refresh_button.clicked.connect(self._app.refresh_engines)
        top.addWidget(self.ref_refresh_button)
        layout.addLayout(top)

        self.ref_note = label("", "faint", wrap=True)
        layout.addWidget(self.ref_note)

        self.ref_stack = QStackedWidget()
        self.ref_table = QTableWidget(0, 4)
        self.ref_table.setHorizontalHeaderLabels(["Flag(s)", "Argument", "Category", "Description"])
        self.ref_table.verticalHeader().setVisible(False)
        self.ref_table.setShowGrid(False)
        self.ref_table.setWordWrap(True)
        self.ref_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.ref_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.ref_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.ref_table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        header = self.ref_table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.ref_table.setColumnWidth(0, 200)
        self.ref_table.setColumnWidth(1, 128)
        self.ref_table.setColumnWidth(2, 156)
        self.ref_table.itemSelectionChanged.connect(self._on_reference_selection_changed)
        self.ref_table.cellDoubleClicked.connect(lambda _r, _c: self._insert_selected_reference())
        self.ref_stack.addWidget(self.ref_table)

        self.ref_empty = QWidget()
        el = QVBoxLayout(self.ref_empty)
        el.setAlignment(Qt.AlignmentFlag.AlignCenter)
        el.setContentsMargins(24, 40, 24, 40)
        self.ref_empty_title = label("Loading reference…", "empty_title")
        self.ref_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ref_empty_text = label("", "empty_text", wrap=True)
        self.ref_empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ref_empty_text.setMaximumWidth(560)
        el.addWidget(self.ref_empty_title)
        el.addWidget(self.ref_empty_text, 0, Qt.AlignmentFlag.AlignHCenter)
        self.ref_stack.addWidget(self.ref_empty)
        layout.addWidget(self.ref_stack, 1)
        return tab

    def _build_dock(self) -> QFrame:
        dock = card()
        dl = QVBoxLayout(dock)
        dl.setContentsMargins(14, 12, 14, 12)
        dl.setSpacing(8)

        # Global extra args row
        extra_row = QHBoxLayout()
        extra_row.setSpacing(10)
        extra_label = label("Global extra arguments", "h3")
        extra_label.setFixedWidth(178)
        extra_row.addWidget(extra_label)
        self.global_extra_input = QLineEdit()
        self.global_extra_input.setProperty("mono", "true")
        self.global_extra_input.setPlaceholderText("--sponsorblock-remove sponsor --write-chapters   (stored in plain text — no credential flags)")
        self.global_extra_input.textChanged.connect(self._on_global_extra_changed)
        extra_row.addWidget(self.global_extra_input, 1)
        dl.addLayout(extra_row)

        # Preview row
        preview_row = QHBoxLayout()
        preview_row.setSpacing(10)
        preview_label = label("Effective advanced args", "field_label")
        preview_label.setFixedWidth(178)
        preview_row.addWidget(preview_label, 0, Qt.AlignmentFlag.AlignTop)
        self.args_preview = QPlainTextEdit()
        self.args_preview.setReadOnly(True)
        self.args_preview.setProperty("mono", "true")
        self.args_preview.setFixedHeight(54)
        self.args_preview.setPlaceholderText("No advanced options set.")
        preview_row.addWidget(self.args_preview, 1)
        dl.addLayout(preview_row)

        # Status + warnings + buttons row
        footer = QHBoxLayout()
        footer.setSpacing(8)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        self.warning_label = QLabel("")
        self.warning_label.setWordWrap(True)
        self.warning_label.setStyleSheet(f"color: {self._theme.color('warning')}; font-size: 12px; background: transparent;")
        self.warning_label.hide()
        self.status_label = label("All changes saved.", "faint", wrap=True)
        text_col.addWidget(self.warning_label)
        text_col.addWidget(self.status_label)
        footer.addLayout(text_col, 1)
        self.discard_button = IconButton("Discard", "rotate", self._theme, color_key="text_muted", variant="ghost", size=14)
        self.discard_button.clicked.connect(self._discard)
        self.save_button = IconButton("Save changes", "save", self._theme, color_key="on_accent", variant="primary", size=14)
        self.save_button.clicked.connect(self._save)
        footer.addWidget(self.discard_button, 0, Qt.AlignmentFlag.AlignVCenter)
        footer.addWidget(self.save_button, 0, Qt.AlignmentFlag.AlignVCenter)
        dl.addLayout(footer)
        return dock

    # ==================================================================== initial
    def _reload_from_settings(self) -> None:
        self._baseline = clean_advanced_values(self._app.settings.get_advanced_values())
        self._pending = copy.deepcopy(self._baseline)
        self._saved_extra = self._app.settings.get_str("advanced.extra_args")
        self._errors.clear()
        self._global_error = ""
        self.global_extra_input.blockSignals(True)
        self.global_extra_input.setText(self._saved_extra)
        self.global_extra_input.blockSignals(False)
        self._populate_categories(select="Network")
        self._rebuild_form()

    def _connect(self) -> None:
        self._app.events.engine_changed.connect(self._on_engine_changed)
        self._theme.changed.connect(self._on_theme_changed)

    def _on_engine_changed(self) -> None:
        self._reload_reference(force=True)

    def _on_theme_changed(self, _name: str) -> None:
        self.warning_label.setStyleSheet(f"color: {self._theme.color('warning')}; font-size: 12px; background: transparent;")
        for row in self._rows.values():
            row._error_label.setStyleSheet(f"color: {self._theme.color('danger')}; font-size: 11px; background: transparent;")

    def on_show(self) -> None:
        if not self._app.ytdlp.is_probing:
            self._reload_reference(force=False)

    # ============================================================== category list
    def _category_counts(self) -> Counter[str]:
        counts: Counter[str] = Counter()
        for key, value in clean_advanced_values(self._pending).items():
            spec = SPECS_BY_KEY.get(key)
            if spec is not None:
                counts[spec.category] += 1
        return counts

    def _populate_categories(self, select: str | None = None) -> None:
        current = select if select is not None else self._current_category()
        counts = self._category_counts()
        self.category_list.blockSignals(True)
        self.category_list.clear()
        total = sum(counts.values())
        all_text = f"{_ALL_CATEGORIES}  ·  {total}" if total else _ALL_CATEGORIES
        self.category_list.addItem(QListWidgetItem(all_text))
        target_row = 0
        for index, category in enumerate(CATEGORY_ORDER, start=1):
            count = counts.get(category, 0)
            text = f"{category}  ·  {count}" if count else category
            item = QListWidgetItem(text)
            item.setToolTip(CATEGORY_DESCRIPTIONS.get(category, ""))
            self.category_list.addItem(item)
            if category == current:
                target_row = index
        self.category_list.setCurrentRow(target_row)
        self.category_list.blockSignals(False)

    def _update_category_counts(self) -> None:
        counts = self._category_counts()
        total = sum(counts.values())
        first = self.category_list.item(0)
        if first is not None:
            first.setText(f"{_ALL_CATEGORIES}  ·  {total}" if total else _ALL_CATEGORIES)
        for index, category in enumerate(CATEGORY_ORDER, start=1):
            item = self.category_list.item(index)
            if item is None:
                continue
            count = counts.get(category, 0)
            item.setText(f"{category}  ·  {count}" if count else category)

    def _current_category(self) -> str:
        row = self.category_list.currentRow()
        if row <= 0:
            return ""
        return CATEGORY_ORDER[row - 1] if row - 1 < len(CATEGORY_ORDER) else ""

    def _on_category_changed(self, _row: int) -> None:
        if self._rebuilding:
            return
        self._rebuild_form()

    def _on_search_changed(self, _text: str) -> None:
        self._rebuild_form()

    # ======================================================================= form
    def _visible_specs(self) -> list[OptionSpec]:
        query = self.search_input.text().strip().lower()
        if query:
            tokens = query.split()
            result: list[OptionSpec] = []
            for spec in ADVANCED_SPECS:
                haystack = f"{spec.label} {spec.flag} {spec.help} {spec.category} {spec.key}".lower()
                if all(token in haystack for token in tokens):
                    result.append(spec)
            return result
        category = self._current_category()
        if category:
            return specs_for_category(category)
        return list(ADVANCED_SPECS)

    def _clear_form(self) -> None:
        self._rows.clear()
        while self.form_layout.count():
            item = self.form_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _rebuild_form(self) -> None:
        self._rebuilding = True
        self._clear_form()
        specs = self._visible_specs()
        query = self.search_input.text().strip()
        category = self._current_category()
        if query:
            self.cat_title.setText("Search results")
            self.cat_desc.setText(f"{len(specs)} option{'s' if len(specs) != 1 else ''} matching “{query}” across all categories.")
        elif category:
            self.cat_title.setText(category)
            self.cat_desc.setText(CATEGORY_DESCRIPTIONS.get(category, ""))
        else:
            self.cat_title.setText(_ALL_CATEGORIES)
            self.cat_desc.setText(f"All {len(ADVANCED_SPECS)} structured options across {len(CATEGORY_ORDER)} categories. Use the list on the left or search to narrow down.")
        self.search_count.setText(f"{len(specs)} of {len(ADVANCED_SPECS)} options")
        active_in_cat = sum(1 for spec in specs if spec.key in clean_advanced_values(self._pending))
        self.reset_category_button.setEnabled(bool(category and not query and active_in_cat > 0))
        if not specs:
            empty = label("No options match this search. Try a flag such as --cookies or a word from the description.", "muted", wrap=True)
            empty.setContentsMargins(4, 18, 4, 18)
            self.form_layout.addWidget(empty)
        else:
            for spec in specs:
                value = self._pending.get(spec.key, False if spec.kind == "bool" else ([] if spec.kind == "multi" else ""))
                row = OptionRow(spec, value, self._theme)
                error = self._errors.get(spec.key, "")
                if error:
                    row.set_invalid(True, error)
                row.changed.connect(self._on_row_changed)
                self.form_layout.addWidget(row)
                self._rows[spec.key] = row
        self.form_layout.addStretch(1)
        self.form_scroll.verticalScrollBar().setValue(0)
        self._rebuilding = False

    # ===================================================================== events
    def _on_row_changed(self, key: str, value: object) -> None:
        spec = SPECS_BY_KEY.get(key)
        if spec is None:
            return
        raw_text = ""
        error = ""
        if spec.kind == "int":
            raw_text = str(value).strip()
            if raw_text:
                try:
                    int(raw_text)
                except ValueError:
                    error = "Enter a whole number (for example 30)."
        if error:
            self._errors[key] = error
            self._pending[key] = raw_text
        else:
            self._errors.pop(key, None)
            normalized = normalize_advanced_value(spec, value)
            if spec.kind == "int" and isinstance(normalized, str):
                normalized = normalized.strip()
            if normalized in ("", [], False, None):
                self._pending.pop(key, None)
            else:
                self._pending[key] = normalized
        row = self._rows.get(key)
        if row is not None:
            row.set_invalid(bool(error), error)
        self._update_category_counts()
        self._after_state_change()

    def _on_global_extra_changed(self, _text: str) -> None:
        self._after_state_change()

    def _compute_global_error(self) -> str:
        text = self.global_extra_input.text().strip()
        if not text:
            return ""
        try:
            tokens = parse_argument_string(text)
        except ValidationError as exc:
            return f"Global extra arguments are invalid: {exc.message}"
        bad = sorted({token.split("=", 1)[0] for token in tokens if is_sensitive_argument_token(token)})
        if bad:
            return (
                "Credential-bearing options cannot be stored in global extra arguments ("
                + ", ".join(bad)
                + "). Configure authentication under Advanced Options → Authentication (session-only) or use the CLI Console."
            )
        return ""

    def _is_dirty(self) -> bool:
        current = clean_advanced_values(self._pending)
        return current != self._baseline or self.global_extra_input.text().strip() != self._saved_extra

    def _update_actions_state(self) -> None:
        self._global_error = self._compute_global_error()
        dirty = self._is_dirty()
        blocking = bool(self._errors) or bool(self._global_error)
        self.save_button.setEnabled(dirty and not blocking)
        self.discard_button.setEnabled(dirty)
        warnings = [w for w in validate_advanced_values(self._pending) if w not in self._errors.values()]
        if self._errors:
            warnings = [f"Fix the highlighted option value before saving." if not w.startswith("Option") else w for w in warnings]
        messages: list[str] = []
        if self._global_error:
            messages.append(self._global_error)
        messages.extend(w for w in dict.fromkeys(warnings) if w)
        if messages:
            self.warning_label.setText("  ".join(messages))
            self.warning_label.show()
        else:
            self.warning_label.hide()
        if self._global_error:
            self.status_label.setText("Global extra arguments need attention.")
            self.status_label.setStyleSheet(f"color: {self._theme.color('danger')};")
        elif self._errors:
            self.status_label.setText("Some option values are invalid.")
            self.status_label.setStyleSheet(f"color: {self._theme.color('danger')};")
        elif dirty:
            parts = []
            if clean_advanced_values(self._pending) != self._baseline:
                parts.append("unsaved advanced option changes")
            if self.global_extra_input.text().strip() != self._saved_extra:
                parts.append("unsaved global argument changes")
            self.status_label.setText("You have " + " and ".join(parts) + ". Press Save changes to apply.")
            self.status_label.setStyleSheet(f"color: {self._theme.color('warning')};")
        else:
            self.status_label.setText("All changes saved. Changes apply to the next download and metadata check.")
            self.status_label.setStyleSheet("")

    def _update_preview(self) -> None:
        if self._errors:
            self.args_preview.setPlainText("# Fix the invalid option value(s) to preview the effective arguments.")
            return
        extra_text = self.global_extra_input.text().strip()
        try:
            args = build_advanced_args(self._pending, strict=False)
        except ValidationError as exc:
            self.args_preview.setPlainText(f"# {exc.message}")
            return
        try:
            extra_tokens = parse_argument_string(extra_text) if extra_text else []
        except ValidationError:
            extra_tokens = []
        combined = [*args, *extra_tokens]
        if not combined:
            self.args_preview.setPlainText("")
        else:
            self.args_preview.setPlainText(format_command(combined, executable="yt-dlp", flags_to_mask=_MASK_FLAGS))

    def _after_state_change(self, *, update_preview: bool = True) -> None:
        self._update_actions_state()
        if update_preview:
            self._update_preview()

    # ==================================================================== actions
    def _discard(self) -> None:
        self._pending = copy.deepcopy(self._baseline)
        self._errors.clear()
        self.global_extra_input.blockSignals(True)
        self.global_extra_input.setText(self._saved_extra)
        self.global_extra_input.blockSignals(False)
        self._update_category_counts()
        self._rebuild_form()
        self._after_state_change()
        self.status_label.setText("Unsaved changes were discarded.")

    def _reset_category(self) -> None:
        category = self._current_category()
        if not category:
            return
        for spec in specs_for_category(category):
            self._pending.pop(spec.key, None)
            self._errors.pop(spec.key, None)
        self._update_category_counts()
        self._rebuild_form()
        self._after_state_change()
        self.status_label.setText(f"Cleared {category} options. Press Save changes to apply.")

    def _save(self) -> None:
        if self._errors or self._compute_global_error():
            self._after_state_change()
            return
        extra_text = self.global_extra_input.text().strip()
        try:
            self._app.settings.set_advanced_values(clean_advanced_values(self._pending))
            self._app.settings.set("advanced.extra_args", extra_text)
        except ValidationError as exc:
            self._app.events.notification.emit("warning", "Advanced options were not saved", exc.message)
            self.status_label.setText(exc.message)
            return
        self._baseline = clean_advanced_values(self._app.settings.get_advanced_values())
        self._pending = copy.deepcopy(self._baseline)
        self._saved_extra = self._app.settings.get_str("advanced.extra_args")
        self._errors.clear()
        self._update_category_counts()
        self._rebuild_form()
        self._after_state_change()
        active = len(self._baseline)
        secret_count = len(self._app.settings.get_advanced_secret_keys())
        detail = f"{active} advanced option(s) active"
        if self._saved_extra:
            detail += " plus global extra arguments"
        if secret_count:
            detail += f" · {secret_count} session-only secret(s) held in memory"
        self._app.events.notification.emit("success", "Advanced options saved", detail + ".")

    def focus_search(self) -> None:
        self.search_input.setFocus()
        self.search_input.selectAll()

    # ============================================================== CLI reference
    def _on_tab_changed(self, index: int) -> None:
        if index == 1:
            self._reload_reference(force=False)

    def _reload_reference(self, *, force: bool) -> None:
        catalog = self._app.ytdlp.help_catalog
        info = self._app.ytdlp.info
        # Refresh category choices from the catalogue.
        categories = tuple(catalog.categories) if catalog.loaded else ()
        existing = tuple(str(self.ref_category.itemData(i) or "") for i in range(1, self.ref_category.count()))
        if categories != existing:
            current = str(self.ref_category.currentData() or "")
            self.ref_category.blockSignals(True)
            self.ref_category.clear()
            self.ref_category.addItem(_ALL_CATEGORIES, "")
            for category in categories:
                self.ref_category.addItem(category, category)
            index = self.ref_category.findData(current)
            self.ref_category.setCurrentIndex(index if index >= 0 else 0)
            self.ref_category.blockSignals(False)
        if catalog.loaded:
            self.ref_note.setText(
                f"Generated live from “yt-dlp --help” for version {info.version or 'unknown'} — "
                f"{len(catalog.options)} options in {len(catalog.categories)} sections. Double-click a row to insert the flag into the CLI Console. "
                "Structured editors cover the most common options; every option listed here stays reachable."
            )
        elif info.available and self._app.ytdlp.is_probing:
            self.ref_note.setText("Waiting for yt-dlp to report its version and option reference…")
        else:
            self.ref_note.setText(
                "The CLI reference is built from the installed yt-dlp. Configure a working yt-dlp executable in Settings → Dependencies, then refresh detection."
            )
        self._refresh_reference_table(force=force)

    def _filtered_reference(self) -> list[HelpOption]:
        catalog = self._app.ytdlp.help_catalog
        if not catalog.loaded:
            return []
        query = self.ref_search.text().strip().lower()
        tokens = query.split() if query else []
        category = str(self.ref_category.currentData() or "")
        result: list[HelpOption] = []
        for option in catalog.options:
            if category and option.category != category:
                continue
            if tokens and not all(token in option.search_text for token in tokens):
                continue
            result.append(option)
        return result

    def _refresh_reference_table(self, force: bool = False) -> None:
        options = self._filtered_reference()
        catalog = self._app.ytdlp.help_catalog
        if not catalog.loaded:
            self._ref_options = []
            self.ref_stack.setCurrentIndex(1)
            if self._app.ytdlp.is_probing:
                self.ref_empty_title.setText("Detecting yt-dlp…")
                self.ref_empty_text.setText("The option reference is parsed from yt-dlp --help as soon as detection completes.")
            else:
                self.ref_empty_title.setText("CLI reference unavailable")
                self.ref_empty_text.setText(
                    self._app.ytdlp.info.error
                    or "yt-dlp was not found. Install it or set its path in Settings → Dependencies to load every option."
                )
            self._on_reference_selection_changed()
            return
        signature = tuple(f"{option.flag}|{option.category}" for option in options)
        if not force and signature == self._ref_signature:
            return
        self._ref_signature = signature
        self._ref_options = options
        self.ref_table.setUpdatesEnabled(False)
        self.ref_table.setRowCount(0)
        if not options:
            self.ref_stack.setCurrentIndex(1)
            self.ref_empty_title.setText("No options match")
            self.ref_empty_text.setText("Try a different search term, or choose “All categories” to see every yt-dlp option.")
            self.ref_table.setUpdatesEnabled(True)
            self._on_reference_selection_changed()
            return
        self.ref_stack.setCurrentIndex(0)
        self.ref_table.setRowCount(len(options))
        for row, option in enumerate(options):
            flags = "  ".join(option.all_flags)
            flag_item = QTableWidgetItem(flags)
            flag_item.setData(Qt.ItemDataRole.UserRole, option)
            flag_item.setToolTip(option.flag)
            self.ref_table.setItem(row, 0, flag_item)
            hint_item = QTableWidgetItem(option.arg_hint or "—")
            hint_item.setToolTip(option.arg_hint or "")
            self.ref_table.setItem(row, 1, hint_item)
            self.ref_table.setItem(row, 2, QTableWidgetItem(option.category))
            desc_item = QTableWidgetItem(option.description)
            desc_item.setToolTip(option.description)
            self.ref_table.setItem(row, 3, desc_item)
        self.ref_table.resizeRowsToContents()
        self.ref_table.setUpdatesEnabled(True)
        self._on_reference_selection_changed()

    def _selected_reference(self) -> HelpOption | None:
        rows = self.ref_table.selectionModel().selectedRows() if self.ref_table.selectionModel() else []
        if not rows:
            return None
        row = rows[0].row()
        item = self.ref_table.item(row, 0)
        if item is None:
            return None
        option = item.data(Qt.ItemDataRole.UserRole)
        return option if isinstance(option, HelpOption) else None

    def _on_reference_selection_changed(self) -> None:
        selected = self._selected_reference()
        self.ref_insert_button.setEnabled(selected is not None)
        self.ref_copy_button.setEnabled(selected is not None)

    @staticmethod
    def _flag_template(option: HelpOption) -> str:
        hint = option.arg_hint.strip()
        return f"{option.flag} {hint}".strip() if hint else option.flag

    def _insert_selected_reference(self) -> None:
        option = self._selected_reference()
        if option is None:
            return
        self.open_cli_requested.emit(self._flag_template(option))

    def _copy_selected_reference(self) -> None:
        option = self._selected_reference()
        if option is None:
            return
        copy_to_clipboard(self._flag_template(option))
        self._app.events.notification.emit("info", "Flag copied", f"{option.flag} was copied to the clipboard.")
