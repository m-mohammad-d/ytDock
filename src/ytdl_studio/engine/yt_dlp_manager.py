"""Async yt-dlp executable detection, help discovery, and self-update."""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from ytdl_studio.core.exceptions import EngineNotFoundError, YtdlStudioError
from ytdl_studio.engine.process_manager import ProcessManager
from ytdl_studio.engine.version_manager import (
    HelpCatalog,
    YtDlpInfo,
    candidate_paths,
    is_executable_file,
    parse_help_text,
)

logger = logging.getLogger(__name__)


class YtDlpManager(QObject):
    """Discovers the installed yt-dlp and keeps its help catalogue current.

    Detection uses short-lived QProcess instances, so even a slow or hung
    executable cannot block the GUI thread. Every probe has a timeout.
    """

    changed = Signal()
    update_output = Signal(str)
    update_finished = Signal(bool, str)

    def __init__(self, process_manager: ProcessManager, configured_path: str = "", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pm = process_manager
        self._configured_path = configured_path
        self._info = YtDlpInfo()
        self._generation = 0
        self._probing = False
        self._probe_keys: set[str] = set()
        self._update_key = "engine:update"

    # ------------------------------------------------------------------ state
    @property
    def info(self) -> YtDlpInfo:
        return self._info

    @property
    def is_probing(self) -> bool:
        return self._probing

    @property
    def version(self) -> str:
        return self._info.version

    @property
    def help_catalog(self) -> HelpCatalog:
        return self._info.help_catalog

    def program(self) -> str:
        if not self._info.available or not self._info.path:
            raise EngineNotFoundError(
                self._info.error or "yt-dlp is not available. Configure its path in Settings → Dependencies."
            )
        return str(self._info.path)

    def set_info_for_testing(self, info: YtDlpInfo) -> None:
        self._info = info
        self.changed.emit()

    # -------------------------------------------------------------- detection
    def set_configured_path(self, path: str) -> None:
        if path.strip() == self._configured_path:
            return
        self._configured_path = path.strip()
        self.refresh()

    def refresh_configured(self, path: str) -> None:
        """Adopt ``path`` as the configured executable and always re-detect.

        Used by explicit refresh actions and diagnostics where detection must
        run even when the configured path has not changed.
        """

        self._configured_path = path.strip()
        self.refresh()

    def refresh(self) -> None:
        """Start asynchronous detection (safe to call repeatedly)."""

        self._generation += 1
        generation = self._generation
        self._cancel_probe_processes()
        self._probing = True
        candidates = candidate_paths(self._configured_path)
        if not candidates:
            self._finish_missing(
                "yt-dlp was not found. Install it, bundle it with the app, or select the executable in Settings → Dependencies.",
                generation,
            )
            return
        self._try_candidate(generation, candidates, 0, [])

    def _try_candidate(self, generation: int, candidates: list[tuple[Path, str]], index: int, errors: list[str]) -> None:
        if generation != self._generation:
            return
        if index >= len(candidates):
            message = "; ".join(errors) if errors else "yt-dlp executable could not be started."
            self._finish_missing(message, generation)
            return
        path, source = candidates[index]
        if not path.exists():
            errors.append(f"Executable not found: {path}")
            self._try_candidate(generation, candidates, index + 1, errors)
            return
        if not path.is_file():
            errors.append(f"Not a file: {path}")
            self._try_candidate(generation, candidates, index + 1, errors)
            return
        if not is_executable_file(path):
            errors.append(f"File is not executable: {path}")
            self._try_candidate(generation, candidates, index + 1, errors)
            return

        key = f"engine:version:{generation}:{index}"
        self._probe_keys.add(key)
        stdout: list[str] = []
        stderr: list[str] = []
        try:
            proc = self._pm.start(key, str(path), ["--version"], timeout_ms=6000)
        except (YtdlStudioError, OSError, RuntimeError, ValueError, TypeError) as exc:
            errors.append(f"Could not start {path}: {exc}")
            self._try_candidate(generation, candidates, index + 1, errors)
            return

        def on_line(stream: str, text: str) -> None:
            (stdout if stream == "stdout" else stderr).append(text)

        def on_finished(code: int, status: str) -> None:
            self._probe_keys.discard(key)
            if generation != self._generation:
                return
            version = next((line.strip() for line in stdout if line.strip()), "")
            if code != 0 or not version:
                detail = " ".join(part.strip() for part in stderr if part.strip())
                errors.append(f"{path} failed version check (exit {code}){': ' + detail if detail else ''}")
                self._try_candidate(generation, candidates, index + 1, errors)
                return
            info = YtDlpInfo(
                path=path, version=version, source=source, available=True, executable=True, error=""
            )
            self._probe_help(generation, info)

        proc.line.connect(on_line)
        proc.finished.connect(on_finished)

    def _probe_help(self, generation: int, info: YtDlpInfo) -> None:
        if generation != self._generation or info.path is None:
            return
        key = f"engine:help:{generation}"
        self._probe_keys.add(key)
        stdout: list[str] = []
        stderr: list[str] = []
        try:
            proc = self._pm.start(key, str(info.path), ["--help"], timeout_ms=9000)
        except (YtdlStudioError, OSError, RuntimeError, ValueError, TypeError) as exc:
            self._finish_success(generation, replace(info, help_catalog=HelpCatalog(error=str(exc))))
            return

        def on_line(stream: str, text: str) -> None:
            (stdout if stream == "stdout" else stderr).append(text)

        def on_finished(code: int, status: str) -> None:
            self._probe_keys.discard(key)
            if generation != self._generation:
                return
            raw_help = "\n".join(stdout)
            if code == 0 and raw_help.strip():
                catalog = parse_help_text(raw_help)
            else:
                catalog = HelpCatalog(
                    raw_text=raw_help,
                    error="yt-dlp --help failed: " + (" ".join(stderr).strip() or f"exit {code}"),
                )
            self._finish_success(generation, replace(info, help_catalog=catalog))

        proc.line.connect(on_line)
        proc.finished.connect(on_finished)

    def _finish_success(self, generation: int, info: YtDlpInfo) -> None:
        if generation != self._generation:
            return
        self._info = info
        self._probing = False
        logger.info(
            "yt-dlp detected",
            extra={"event": "engine.detected", "url": None, "exit_code": 0},
        )
        logger.info("yt-dlp %s at %s (%s)", info.version, info.path, info.source)
        self.changed.emit()

    def _finish_missing(self, message: str, generation: int) -> None:
        if generation != self._generation:
            return
        self._info = YtDlpInfo(error=message)
        self._probing = False
        logger.warning("yt-dlp not available: %s", message)
        self.changed.emit()

    def _cancel_probe_processes(self) -> None:
        for key in list(self._probe_keys):
            self._pm.terminate(key, grace_ms=500)
        self._probe_keys.clear()

    # ------------------------------------------------------------------ update
    def self_update(self, target: str = "") -> bool:
        """Run yt-dlp's official updater (stable channel unless ``target`` set)."""

        if not self._info.available or not self._info.path:
            return False
        if self._pm.is_running(self._update_key):
            return False
        args = ["-U"] if not target.strip() else ["--update-to", target.strip()]
        try:
            proc = self._pm.start(self._update_key, str(self._info.path), args, timeout_ms=180_000)
        except (YtdlStudioError, OSError, RuntimeError, ValueError, TypeError) as exc:
            logger.warning("Could not start yt-dlp update: %s", exc)
            return False
        output: list[str] = []

        def on_line(stream: str, text: str) -> None:
            output.append(text)
            self.update_output.emit(text)

        def on_finished(code: int, status: str) -> None:
            success = code == 0
            summary = "\n".join(output[-40:]).strip()
            if success:
                logger.info("yt-dlp update finished successfully")
            else:
                logger.warning("yt-dlp update failed (exit %s)", code)
            self._last_update_result = (success, summary or ("Update completed." if success else f"Updater exited with code {code}."))
            self.update_finished.emit(success, self._last_update_result[1])
            self.refresh()

        proc.line.connect(on_line)
        proc.finished.connect(on_finished)
        self._update_process = proc
        self._update_output = output
        return True

    def update_process(self):
        return getattr(self, "_update_process", None)

    def last_update_result(self) -> tuple[bool, str]:
        return getattr(self, "_last_update_result", (False, ""))
