"""CLI Console page: run ad-hoc yt-dlp commands with live, redacted output."""

from __future__ import annotations

import shlex
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.core.exceptions import InvalidTaskStateError, ValidationError
from ytdl_studio.services.cli_runner import (
    PreparedCliCommand,
    is_preset_safe,
    sensitive_tokens,
)
from ytdl_studio.ui.components.common import (
    Badge,
    IconButton,
    IconTile,
    PageHeader,
    card,
    label,
)
from ytdl_studio.ui.desktop import copy_to_clipboard
from ytdl_studio.ui.theme import ThemeManager
from ytdl_studio.utils.validation import parse_argument_string

_MAX_ENTRIES = 4000
_KIND_COLORS: dict[str, tuple[str, bool, bool]] = {
    # kind: (palette key, bold, italic)
    "command": ("accent", True, False),
    "stdout": ("text", False, False),
    "stderr": ("danger", False, False),
    "notice": ("text_muted", False, True),
    "success": ("success", True, False),
    "error": ("danger", True, False),
}


class CliConsolePage(QWidget):
    navigate_requested = Signal(str)

    def __init__(self, app: ApplicationContext, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._app = app
        self._theme = theme
        self._entries: list[tuple[str, str]] = []
        self._presets: list[dict[str, str]] = []
        self._last_exit_code: int | None = None
        self._build()
        self._load_presets()
        self._connect()
        self._refresh_program()
        self._update_template_commands()
        self._append(
            "notice",
            "Commands run yt-dlp directly as an argument list — no shell is involved. Output is shown with credentials masked.",
        )
        self._append(
            "notice",
            "CLI Console runs are ad-hoc: they are not added to Download History and cannot be paused or resumed. Use New Download for tracked downloads.",
        )
        self._update_sensitive_hint()

    # ===================================================================== build
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 22)
        outer.setSpacing(14)

        outer.addWidget(PageHeader(
            "CLI Console",
            "Run any yt-dlp command directly. Every flag in the CLI reference works here, including options without a dedicated control.",
            self._theme,
        ))

        # ------------------------------------------------------------- command card
        command_card = card()
        cl = QVBoxLayout(command_card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)

        input_row = QHBoxLayout()
        input_row.setSpacing(8)
        program_tile = IconTile("terminal", self._theme, color_key="accent", tile_key="accent_soft", size=38, icon_size=18)
        input_row.addWidget(program_tile)
        self.program_label = label("yt-dlp", "h3")
        self.program_label.setProperty("mono", "true")
        self.program_label.setToolTip("The executable that will be launched")
        input_row.addWidget(self.program_label)

        self.command_input = QLineEdit()
        self.command_input.setObjectName("CliInput")
        self.command_input.setPlaceholderText("Arguments — for example: -F \"https://…\" or --dump-single-json --flat-playlist \"URL\"")
        self.command_input.setClearButtonEnabled(False)
        self.command_input.returnPressed.connect(self._on_run_clicked)
        self.command_input.textChanged.connect(self._on_text_changed)
        input_row.addWidget(self.command_input, 1)

        self.run_button = IconButton("Run", "play", self._theme, color_key="on_accent", variant="primary", size=14)
        self.run_button.setToolTip("Run this command (Enter)")
        self.run_button.clicked.connect(self._on_run_clicked)
        input_row.addWidget(self.run_button)
        self.stop_button = IconButton("Stop", "stop", self._theme, color_key="danger", variant="danger", size=14)
        self.stop_button.setToolTip("Terminate the running command")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self._stop)
        input_row.addWidget(self.stop_button)
        cl.addLayout(input_row)

        hint_row = QHBoxLayout()
        hint_row.setSpacing(6)
        hint_row.addWidget(IconTile("info", self._theme, color_key="info", tile_key="info_soft", size=24, icon_size=13))
        self.secret_hint = label("", "faint", wrap=True)
        hint_row.addWidget(self.secret_hint, 1)
        self.secret_hint_badge = Badge("Credentials masked", "warning")
        self.secret_hint_badge.hide()
        hint_row.addWidget(self.secret_hint_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        cl.addLayout(hint_row)

        # -------------------------------------------------------------- templates
        templates_head = QHBoxLayout()
        templates_head.setSpacing(8)
        templates_head.addWidget(label("Quick templates", "field_label"))
        templates_head.addStretch(1)
        self.templates_note = label("Click to load into the command field, then replace URL with your link.", "faint")
        templates_head.addWidget(self.templates_note)
        cl.addLayout(templates_head)

        self.templates_grid = QGridLayout()
        self.templates_grid.setHorizontalSpacing(8)
        self.templates_grid.setVerticalSpacing(7)
        self._template_buttons: list[tuple[IconButton, str]] = []
        cl.addLayout(self.templates_grid)

        outer.addWidget(command_card)

        # ---------------------------------------------------------------- presets
        preset_card = card()
        pl = QHBoxLayout(preset_card)
        pl.setContentsMargins(16, 10, 16, 10)
        pl.setSpacing(8)
        pl.addWidget(label("Saved presets", "field_label"))
        self.preset_combo = QComboBox()
        self.preset_combo.setMinimumWidth(280)
        self.preset_combo.setMaximumWidth(460)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_selected)
        pl.addWidget(self.preset_combo, 1)
        self.save_preset_button = IconButton("Save current…", "save", self._theme, color_key="text", variant="secondary", size=14)
        self.save_preset_button.clicked.connect(self._save_preset)
        pl.addWidget(self.save_preset_button)
        self.delete_preset_button = IconButton("", "trash", self._theme, color_key="danger", variant="icon_danger", icon_only=True, tooltip="Delete the selected preset")
        self.delete_preset_button.clicked.connect(self._delete_preset)
        pl.addWidget(self.delete_preset_button)
        outer.addWidget(preset_card)

        # ---------------------------------------------------------------- console
        console_card = card()
        col = QVBoxLayout(console_card)
        col.setContentsMargins(14, 12, 14, 14)
        col.setSpacing(8)
        console_head = QHBoxLayout()
        console_head.setSpacing(8)
        console_head.addWidget(label("Output", "h3"))
        self.status_badge = Badge("Idle", "muted")
        console_head.addWidget(self.status_badge)
        self.exit_label = label("", "faint")
        console_head.addWidget(self.exit_label)
        console_head.addStretch(1)
        self.autoscroll_button = IconButton("Auto-scroll", "chevron_down", self._theme, color_key="text_muted", variant="ghost", size=13)
        self.autoscroll_button.setCheckable(True)
        self.autoscroll_button.setChecked(True)
        self.autoscroll_button.setToolTip("Keep the newest output in view while a command runs")
        console_head.addWidget(self.autoscroll_button)
        self.copy_output_button = IconButton("Copy output", "copy", self._theme, color_key="text_muted", variant="ghost", size=13)
        self.copy_output_button.clicked.connect(self._copy_output)
        console_head.addWidget(self.copy_output_button)
        self.clear_button = IconButton("Clear", "trash", self._theme, color_key="text_muted", variant="ghost", size=13)
        self.clear_button.clicked.connect(self._clear_output)
        console_head.addWidget(self.clear_button)
        col.addLayout(console_head)

        self.console = QPlainTextEdit()
        self.console.setObjectName("Console")
        self.console.setReadOnly(True)
        self.console.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.console.setMaximumBlockCount(_MAX_ENTRIES)
        self.console.setPlaceholderText("Command output appears here…")
        col.addWidget(self.console, 1)
        outer.addWidget(console_card, 1)

    def _make_templates(self) -> list[tuple[str, str]]:
        directory = self._app.settings.get_str("download.directory")
        path_part = f"-P {shlex.quote(directory)}" if directory else ""

        def with_url(*parts: str) -> str:
            return " ".join(part for part in (*parts, path_part, '"URL"') if part)

        return [
            ("Version", "--version"),
            ("List formats", '-F "URL"'),
            ("Inspect metadata", '--dump-single-json --flat-playlist "URL"'),
            ("Best MP4", with_url('-f "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b"', "--merge-output-format mp4")),
            ("MP3 audio", with_url("-x --audio-format mp3 --audio-quality 0")),
            ("Embed subtitles", with_url('--write-subs --sub-langs "en" --embed-subs')),
            ("SponsorBlock", with_url("--sponsorblock-remove sponsor,selfpromo")),
            ("Update yt-dlp", "-U"),
        ]

    def _update_template_commands(self) -> None:
        templates = self._make_templates()
        if not self._template_buttons:
            for index, (title, command) in enumerate(templates):
                button = IconButton(title, "", self._theme, color_key="text", variant="chip", size=13)
                button.setToolTip(command)
                button.clicked.connect(lambda _checked=False, cmd=command: self._apply_template(cmd))
                self.templates_grid.addWidget(button, index // 4, index % 4)
                self._template_buttons.append((button, command))
                for column in range(4):
                    self.templates_grid.setColumnStretch(column, 1)
        else:
            for (button, _old), (_title, command) in zip(self._template_buttons, templates):
                button.setToolTip(command)
                try:
                    button.clicked.disconnect()
                except (RuntimeError, TypeError):
                    pass
                button.clicked.connect(lambda _checked=False, cmd=command: self._apply_template(cmd))
            self._template_buttons = [(button, command) for (button, _old), (_t, command) in zip(self._template_buttons, templates)]

    # =================================================================== signals
    def _connect(self) -> None:
        runner = self._app.cli_runner
        runner.started.connect(self._on_started)
        runner.output.connect(self._on_output)
        runner.finished.connect(self._on_finished)
        self._theme.changed.connect(self._on_theme_changed)
        self._app.events.engine_changed.connect(self._on_engine_changed)
        self._app.events.settings_changed.connect(self._on_setting_changed)

    def on_show(self) -> None:
        self.command_input.setFocus()
        self._refresh_program()
        self._update_sensitive_hint()

    # ================================================================ state sync
    def _refresh_program(self) -> None:
        info = self._app.ytdlp.info
        program = info.program if info.available else "yt-dlp"
        display_name = Path(program).name or "yt-dlp"
        self.program_label.setText(display_name)
        if info.available:
            self.program_label.setToolTip(f"yt-dlp {info.version} — {program}")
            self.command_input.setEnabled(True)
            self.run_button.setEnabled(not self._app.cli_runner.is_running)
            self.command_input.setPlaceholderText("Arguments — for example: -F \"https://…\" or --dump-single-json --flat-playlist \"URL\"")
        else:
            self.program_label.setToolTip(info.error or "yt-dlp was not detected")
            self.command_input.setEnabled(False)
            self.run_button.setEnabled(False)
            self.command_input.setPlaceholderText("yt-dlp is not available. Install it or set its path in Settings → Dependencies.")
        self._update_run_enabled()

    def _on_engine_changed(self) -> None:
        self._refresh_program()

    def _on_setting_changed(self, key: str) -> None:
        if key == "download.directory":
            self._update_template_commands()

    def _on_theme_changed(self, _name: str) -> None:
        self._rerender()

    def _on_text_changed(self, _text: str) -> None:
        self._update_sensitive_hint()
        self._update_run_enabled()

    def _update_run_enabled(self) -> None:
        running = self._app.cli_runner.is_running
        available = self._app.ytdlp.info.available
        self.run_button.setEnabled(available and not running and bool(self.command_input.text().strip()))
        self.stop_button.setEnabled(running)
        self.save_preset_button.setEnabled(not running and bool(self.command_input.text().strip()))

    def _update_sensitive_hint(self) -> None:
        text = self.command_input.text().strip()
        flags: list[str] = []
        if text:
            try:
                tokens = parse_argument_string(text)
            except ValidationError:
                tokens = []
            flags = sorted(set(sensitive_tokens(tokens)))
        if flags:
            self.secret_hint.setText(
                "Credential-bearing option(s) detected: "
                + ", ".join(flags)
                + ". Values are masked in the output and the command cannot be saved as a preset."
            )
            self.secret_hint_badge.show()
        else:
            self.secret_hint.setText(
                "Paste arguments or a full yt-dlp command. Quotes follow standard shell rules for grouping only; nothing is passed to a shell."
            )
            self.secret_hint_badge.hide()

    # ================================================================== templates
    def _apply_template(self, command: str) -> None:
        self.command_input.setText(command)
        self.command_input.setFocus()
        marker = command.find('"URL"')
        if marker >= 0:
            self.command_input.setSelection(marker + 1, 3)
        else:
            self.command_input.setCursorPosition(len(command))

    def insert_command(self, text: str) -> None:
        """Append a flag template (from the CLI reference) to the command field."""

        addition = text.strip()
        if not addition:
            return
        existing = self.command_input.text().strip()
        self.command_input.setText(f"{existing} {addition}" if existing else addition)
        self.command_input.setFocus()
        self.command_input.setCursorPosition(len(self.command_input.text()))

    # ==================================================================== presets
    def _load_presets(self) -> None:
        raw = self._app.settings.get("cli.presets", [])
        cleaned: list[dict[str, str]] = []
        for item in raw if isinstance(raw, list) else []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            command = str(item.get("command", "")).strip()
            if not name or not command:
                continue
            try:
                tokens = parse_argument_string(command)
            except ValidationError:
                continue
            safe, _reason = is_preset_safe(tokens)
            if not safe:
                continue
            cleaned.append({"name": name, "command": command})
        self._presets = cleaned
        self._populate_preset_combo()

    def _populate_preset_combo(self) -> None:
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self.preset_combo.addItem("Choose a saved preset…", -1)
        for index, preset in enumerate(self._presets):
            self.preset_combo.addItem(preset["name"], index)
        self.preset_combo.setCurrentIndex(0)
        self.preset_combo.blockSignals(False)
        self.delete_preset_button.setEnabled(False)

    def _on_preset_selected(self, index: int) -> None:
        data = self.preset_combo.itemData(index)
        self.delete_preset_button.setEnabled(isinstance(data, int) and 0 <= data < len(self._presets))
        if isinstance(data, int) and 0 <= data < len(self._presets):
            self.command_input.setText(self._presets[data]["command"])
            self.command_input.setFocus()

    def _save_preset(self) -> None:
        text = self.command_input.text().strip()
        if not text:
            return
        try:
            prepared = self._app.cli_runner.prepare(text)
        except ValidationError as exc:
            self._app.events.notification.emit("warning", "Preset not saved", exc.message)
            return
        safe, reason = is_preset_safe(prepared.tokens)
        if not safe:
            self._app.events.notification.emit("warning", "Preset not saved", reason)
            self._report("error", reason)
            return
        name, accepted = QInputDialog.getText(self, "Save CLI preset", "Preset name:", text=self._suggested_name(text))
        name = (name or "").strip()
        if not accepted or not name:
            return
        if len(name) > 48:
            name = name[:48].rstrip()
        existing = next((i for i, p in enumerate(self._presets) if p["name"].lower() == name.lower()), None)
        if existing is not None:
            from ytdl_studio.ui.dialogs import confirm

            if not confirm(self, "Replace preset", f"A preset named “{self._presets[existing]['name']}” already exists. Replace it?", confirm_text="Replace"):
                return
            selected = self._presets[existing]["name"]
            self._presets[existing] = {"name": selected, "command": text}
        else:
            selected = name
            self._presets.append({"name": name, "command": text})
        self._store_presets(selected_name=selected)
        self._app.events.notification.emit("success", "Preset saved", f"“{selected}” was saved. Presets contain no credentials.")

    def _store_presets(self, *, selected_name: str = "") -> None:
        try:
            self._app.settings.set("cli.presets", [dict(p) for p in self._presets])
        except ValidationError as exc:
            self._app.events.notification.emit("warning", "Preset not saved", exc.message)
            return
        self._populate_preset_combo()
        if selected_name:
            index = self.preset_combo.findText(selected_name)
            if index > 0:
                self.preset_combo.blockSignals(True)
                self.preset_combo.setCurrentIndex(index)
                self.preset_combo.blockSignals(False)
                self.delete_preset_button.setEnabled(True)

    @staticmethod
    def _suggested_name(text: str) -> str:
        try:
            tokens = parse_argument_string(text)
        except ValidationError:
            tokens = text.split()
        flag_tokens = [token for token in tokens if token.startswith("-")]
        if flag_tokens:
            label = flag_tokens[0].lstrip("-")
            for token in flag_tokens[1:3]:
                label += " " + token.lstrip("-")
            return label[:40]
        return "Preset"

    def _delete_preset(self) -> None:
        data = self.preset_combo.currentData()
        if not isinstance(data, int) or not (0 <= data < len(self._presets)):
            return
        preset = self._presets[data]
        from ytdl_studio.ui.dialogs import confirm

        if not confirm(self, "Delete preset", f"Delete the saved preset “{preset['name']}”?", confirm_text="Delete", destructive=True):
            return
        del self._presets[data]
        self._store_presets()
        self._app.events.notification.emit("success", "Preset deleted", f"“{preset['name']}” was removed.")

    # ===================================================================== running
    def _on_run_clicked(self) -> None:
        if self._app.cli_runner.is_running:
            return
        text = self.command_input.text().strip()
        if not text:
            self._app.events.notification.emit("info", "Nothing to run", "Enter yt-dlp arguments or load a quick template first.")
            return
        if not self._app.ytdlp.info.available:
            self._app.events.notification.emit("warning", "yt-dlp unavailable", "Install yt-dlp or set its path in Settings → Dependencies.")
            self._report("error", "yt-dlp is not available. Configure it in Settings → Dependencies and try again.")
            return
        self._last_exit_code = None
        try:
            from ytdl_studio.ui.dialogs import confirm
            if not confirm(self, "Run custom yt-dlp arguments?", "Custom options can run local commands or overwrite files. Only run arguments you trust.",confirm_text="Run"):
                return
            self._app.cli_runner.run(text)
        except (ValidationError, InvalidTaskStateError) as exc:
            message = exc.message if isinstance(exc, ValidationError) else str(exc)
            self._report("error", message)
            self._app.events.notification.emit("warning", "Command not started", message)

    def _stop(self) -> None:
        if self._app.cli_runner.stop():
            self._report("notice", "Stopping the running process…")
            self.status_badge.set_state("Stopping", "warning")

    # ================================================================ runner slots
    def _on_started(self, prepared: PreparedCliCommand) -> None:
        self._report("command", f"$ {prepared.display}")
        self.status_badge.set_state("Running", "accent")
        self.exit_label.setText("")
        self._sync_running_state()

    def _on_output(self, stream: str, line: str) -> None:
        kind = "stderr" if stream == "stderr" else "stdout"
        text = line.rstrip("\r\n")
        if not text:
            return
        # yt-dlp progress bars use carriage returns; split them into lines.
        for piece in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            piece = piece.rstrip()
            if not piece:
                continue
            prefix = "! " if kind == "stderr" and not piece.lower().startswith(("error", "warning")) else ""
            self._append(kind, prefix + piece)

    def _on_finished(self, code: int, status: str) -> None:
        self._last_exit_code = code
        if code == 0:
            self.status_badge.set_state("Completed", "success")
            self.exit_label.setText("exit code 0")
            self._append("success", "Process finished successfully (exit code 0).")
        else:
            self.status_badge.set_state("Failed", "danger")
            self.exit_label.setText(f"exit code {code} · {status}")
            self._append("error", f"Process ended with exit code {code} ({status}).")
        self._sync_running_state()

    def _sync_running_state(self) -> None:
        running = self._app.cli_runner.is_running
        self.stop_button.setEnabled(running)
        self._update_run_enabled()

    # ====================================================================== output
    def _append(self, kind: str, text: str) -> None:
        self._entries.append((kind, text))
        if len(self._entries) > _MAX_ENTRIES:
            self._entries = self._entries[-_MAX_ENTRIES:]
            self._rerender()
            return
        self._insert_entry(kind, text)
        if self.autoscroll_button.isChecked():
            bar = self.console.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _report(self, kind: str, text: str) -> None:
        self._append(kind, text)

    def _format_for(self, kind: str) -> QTextCharFormat:
        color_key, bold, italic = _KIND_COLORS.get(kind, _KIND_COLORS["stdout"])
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(self._theme.color(color_key)))
        fmt.setFontFamilies([self._theme.mono_family])
        if bold:
            fmt.setFontWeight(QFont.Weight.DemiBold)
        if italic:
            fmt.setFontItalic(True)
        return fmt

    def _insert_entry(self, kind: str, text: str) -> None:
        cursor = QTextCursor(self.console.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if not self.console.document().isEmpty():
            cursor.insertBlock()
        cursor.insertText(text, self._format_for(kind))
        self.console.setTextCursor(cursor)

    def _rerender(self) -> None:
        self.console.clear()
        for kind, text in self._entries:
            self._insert_entry(kind, text)
        if self.autoscroll_button.isChecked():
            bar = self.console.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _copy_output(self) -> None:
        if not self._entries:
            self._app.events.notification.emit("info", "Nothing to copy", "The console is empty.")
            return
        copy_to_clipboard("\n".join(text for _kind, text in self._entries))
        self._app.events.notification.emit("info", "Output copied", "The redacted console output was copied to the clipboard.")

    def _clear_output(self) -> None:
        self._entries.clear()
        self.console.clear()
