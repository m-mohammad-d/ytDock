"""Ad-hoc CLI Console execution through the shared QProcess manager.

Commands are tokenised without a shell and executed as argv lists against the
configured yt-dlp executable. Output is redacted before it reaches the UI.
CLI Console runs are deliberately not added to download history; use the
structured New Download workflow for tracked, resumable downloads.
"""

from __future__ import annotations

import logging
import shlex
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

from ytdl_studio.core.exceptions import InvalidTaskStateError, ValidationError
from ytdl_studio.engine.process_manager import ManagedProcess, ProcessManager
from ytdl_studio.engine.yt_dlp_manager import YtDlpManager
from ytdl_studio.utils.redaction import (
    is_sensitive_flag,
    mask_secret_values,
    redact_args,
    redact_text,
)
from ytdl_studio.utils.validation import parse_argument_string, validate_cli_tokens

logger = logging.getLogger(__name__)

CLI_PROCESS_KEY = "cli:console"
_EXECUTABLE_NAMES = ("yt-dlp", "yt-dlp.exe", "yt-dlp_linux", "yt-dlp_macos")


@dataclass(frozen=True)
class PreparedCliCommand:
    tokens: tuple[str, ...]
    display_args: tuple[str, ...]
    program: str

    @property
    def display(self) -> str:
        parts = [self.program, *self.display_args]
        return " ".join(
            shlex.quote(part) if part and any(ch.isspace() or ch in "\"'\\$`" for ch in part) else part
            for part in parts
        )


def sensitive_tokens(tokens: list[str] | tuple[str, ...]) -> list[str]:
    """Return flags in ``tokens`` that would carry or request a credential."""

    found: list[str] = []
    for token in tokens:
        if not token.startswith("-") or token == "-":
            continue
        flag = token.split("=", 1)[0]
        if is_sensitive_flag(flag):
            found.append(flag)
    return found


def is_preset_safe(tokens: list[str] | tuple[str, ...]) -> tuple[bool, str]:
    """CLI presets are stored in plaintext, so credentials cannot be saved."""

    from ytdl_studio.utils.redaction import contains_credentials
    unsafe = sensitive_tokens(tokens)
    if not unsafe and contains_credentials(tokens):
        return False, "Remove credentials before saving this preset."
    if unsafe:
        unique = sorted(set(unsafe))
        return False, (
            "This command contains credential-bearing option(s) ("
            + ", ".join(unique)
            + ") and cannot be saved as a preset. Presets are stored unencrypted."
        )
    return True, ""


def collect_secret_values(tokens: list[str] | tuple[str, ...]) -> list[str]:
    """Extract literal secret values from tokens so they can be masked in output."""

    secrets: list[str] = []
    expect_secret = False
    for token in tokens:
        if expect_secret:
            if token.startswith("-") and token != "-":
                # The flag had no value; do not swallow the next flag.
                expect_secret = False
            else:
                if len(token) >= 2:
                    secrets.append(token)
                expect_secret = False
                continue
        if token.startswith("-") and token != "-":
            if "=" in token:
                flag, value = token.split("=", 1)
                if is_sensitive_flag(flag) and len(value) >= 2:
                    secrets.append(value)
            elif is_sensitive_flag(token):
                expect_secret = True
    return secrets


class CliRunner(QObject):
    """Runs one ad-hoc yt-dlp command at a time with live, redacted output."""

    started = Signal(object)          # PreparedCliCommand
    output = Signal(str, str)         # stream, redacted line
    finished = Signal(int, str)       # exit code, exit status

    def __init__(self, process_manager: ProcessManager, ytdlp: YtDlpManager, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pm = process_manager
        self._ytdlp = ytdlp
        self._process: ManagedProcess | None = None
        self._secrets: list[str] = []
        self.is_running = False
        self.last_command: PreparedCliCommand | None = None

    def prepare(self, text: str) -> PreparedCliCommand:
        raw = (text or "").strip()
        if not raw:
            raise ValidationError("Enter a yt-dlp command or arguments to run.")
        tokens = parse_argument_string(raw)
        if not tokens:
            raise ValidationError("Enter a yt-dlp command or arguments to run.")
        if tokens[0].lower() in {name.lower() for name in _EXECUTABLE_NAMES} or tokens[0] == self._ytdlp.program():
            tokens = tokens[1:]
        if not tokens:
            raise ValidationError("Enter yt-dlp arguments after the executable name.")
        ok, message = validate_cli_tokens(tokens)
        if not ok:
            raise ValidationError(message)
        program = self._ytdlp.program() if self._ytdlp.info.available else "yt-dlp"
        return PreparedCliCommand(
            tokens=tuple(tokens),
            display_args=tuple(redact_args(tokens)),
            program=program,
        )

    def run(self, command_text: str) -> PreparedCliCommand:
        if self.is_running:
            raise InvalidTaskStateError("A CLI Console command is already running. Stop it before starting another.")
        prepared = self.prepare(command_text)
        program = self._ytdlp.program()
        secrets = collect_secret_values(prepared.tokens)
        self._secrets = secrets
        proc = self._pm.start(CLI_PROCESS_KEY, program, list(prepared.tokens), timeout_ms=None)
        self._process = proc
        self.is_running = True
        self.last_command = prepared
        logger.info(
            "CLI Console run started",
            extra={"event": "cli.start"},
        )
        # Never log raw tokens: they may contain secrets the redactor cannot
        # associate with a flag (for example inside a positional search query).
        logger.debug("CLI Console argv: %s", prepared.display)

        def on_line(stream: str, line: str) -> None:
            self.output.emit(stream, self._sanitize(line))

        def on_failed(message: str) -> None:
            self.output.emit("stderr", self._sanitize(f"ERROR: {message}"))

        def on_finished(code: int, status: str) -> None:
            self.is_running = False
            self._process = None
            logger.info("CLI Console run finished (exit %s, %s)", code, status)
            self.finished.emit(code, status)

        proc.line.connect(on_line)
        proc.failed.connect(on_failed)
        proc.finished.connect(on_finished)
        self.started.emit(prepared)
        return prepared

    def stop(self) -> bool:
        if not self.is_running or self._process is None:
            return False
        self._pm.terminate(CLI_PROCESS_KEY, grace_ms=3000)
        return True

    def _sanitize(self, text: str) -> str:
        return mask_secret_values(redact_text(text), self._secrets)

    def shutdown(self) -> None:
        if self.is_running:
            self._pm.terminate(CLI_PROCESS_KEY, grace_ms=800)
