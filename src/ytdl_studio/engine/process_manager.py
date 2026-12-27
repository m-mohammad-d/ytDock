"""Asynchronous child-process management built on QProcess.

Every child process is a separate QProcess with an explicit argv list. No
shell is ever involved. On POSIX, children get their own session/process
group so pause, resume, and cancel also reach ffmpeg/ffprobe descendants.
"""

from __future__ import annotations

import codecs
import logging
import os
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from ytdl_studio.core.exceptions import ProcessStartError
from ytdl_studio.utils.redaction import redact_text

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"
_IS_POSIX = os.name == "posix"
_SUPPORTS_PAUSE = _IS_POSIX


class ManagedProcess(QObject):
    """A single QProcess with line-oriented, decoded, non-blocking output."""

    started = Signal()
    line = Signal(str, str)            # stream ("stdout" | "stderr"), line text
    finished = Signal(int, str)        # exit code, exit status
    failed = Signal(str)               # human-readable start/runtime failure

    def __init__(
        self,
        key: str,
        program: str,
        args: Sequence[str],
        *,
        parent: QObject | None = None,
        timeout_ms: int | None = None,
        env: dict[str, str] | None = None,
        working_directory: str | None = None,
    ) -> None:
        super().__init__(parent)
        if not args:
            raise ProcessStartError("A process requires at least one argument.")
        if any("\x00" in str(token) for token in [program, *args]):
            raise ProcessStartError("Process arguments must not contain NUL characters.")
        self.key = key
        self.program = program
        self.args = [str(token) for token in args]
        self.timed_out = False
        self.termination_requested = False
        self._finished = False
        self._failure_reported = False
        self._stdout_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._stderr_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._stdout_buffer = ""
        self._stderr_buffer = ""

        process = QProcess(self)
        self._process = process
        process.setProgram(program)
        process.setArguments(self.args)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        if env is not None:
            environment = process.processEnvironment()
            for name, value in env.items():
                environment.insert(name, value)
            process.setProcessEnvironment(environment)
        if working_directory:
            process.setWorkingDirectory(working_directory)
        if _IS_POSIX:
            # Put yt-dlp and its ffmpeg children in a dedicated process group.
            try:
                process.setChildProcessModifier(self._make_process_group_leader)
            except (AttributeError, RuntimeError):  # pragma: no cover - older Qt
                pass

        process.started.connect(self.started.emit)
        process.readyReadStandardOutput.connect(self._read_stdout)
        process.readyReadStandardError.connect(self._read_stderr)
        process.finished.connect(self._on_qprocess_finished)
        process.errorOccurred.connect(self._on_qprocess_error)

        self._timeout_timer: QTimer | None = None
        if timeout_ms and timeout_ms > 0:
            self._timeout_timer = QTimer(self)
            self._timeout_timer.setSingleShot(True)
            self._timeout_timer.setInterval(timeout_ms)
            self._timeout_timer.timeout.connect(self._on_timeout)

    @staticmethod
    def _make_process_group_leader() -> None:  # pragma: no cover - runs in forked child
        os.setsid()

    # ------------------------------------------------------------------ control
    def start(self) -> None:
        logger.info("Starting process", extra={"event": "process.start", "task_id": self.key})
        self._process.start()
        if self._timeout_timer is not None:
            self._timeout_timer.start()

    def is_running(self) -> bool:
        return self._process.state() != QProcess.ProcessState.NotRunning

    def process_id(self) -> int:
        return int(self._process.processId() or 0)

    def suspend(self) -> bool:
        """Pause the whole process group. Returns False where unsupported."""

        if not _SUPPORTS_PAUSE:
            return False
        pid = self.process_id()
        if pid <= 0 or not self.is_running():
            return False
        try:
            os.killpg(pid, signal.SIGSTOP)
            return True
        except (ProcessLookupError, PermissionError, OSError):
            # Fall back to the direct child if the group disappeared.
            try:
                os.kill(pid, signal.SIGSTOP)
                return True
            except OSError:
                return False

    def resume(self) -> bool:
        if not _SUPPORTS_PAUSE:
            return False
        pid = self.process_id()
        if pid <= 0 or not self.is_running():
            return False
        try:
            os.killpg(pid, signal.SIGCONT)
            return True
        except (ProcessLookupError, PermissionError, OSError):
            try:
                os.kill(pid, signal.SIGCONT)
                return True
            except OSError:
                return False

    def terminate(self, *, grace_ms: int = 4000) -> None:
        """Ask the process (group) to exit, then kill it after the grace period."""

        if not self.is_running():
            return
        self.termination_requested = True
        self._signal_terminate()
        key = self.key
        QTimer.singleShot(grace_ms, lambda: self._delayed_kill(key))

    def kill(self) -> None:
        if not self.is_running():
            return
        self.termination_requested = True
        self._signal_kill()

    def _signal_terminate(self) -> None:
        pid = self.process_id()
        if _IS_POSIX and pid > 0:
            try:
                os.killpg(pid, signal.SIGTERM)
                return
            except OSError:
                pass
        self._process.terminate()

    def _signal_kill(self) -> None:
        pid = self.process_id()
        if _IS_POSIX and pid > 0:
            try:
                os.killpg(pid, signal.SIGKILL)
                # QProcess may still need a nudge to notice and reap.
                if self.is_running():
                    self._process.kill()
                return
            except OSError:
                pass
        self._process.kill()
        if _IS_WINDOWS and pid > 0:
            _kill_windows_tree(pid)

    def _delayed_kill(self, key: str) -> None:
        # The QObject may have been deleted by the manager already.
        try:
            if self.is_running():
                logger.warning("Process did not exit after terminate; killing", extra={"task_id": key})
                self._signal_kill()
        except RuntimeError:  # wrapped C++ object deleted
            return

    def _on_timeout(self) -> None:
        if self.is_running():
            self.timed_out = True
            logger.warning("Process timed out; terminating", extra={"task_id": self.key})
            self.terminate(grace_ms=1500)

    # -------------------------------------------------------------------- output
    def _read_stdout(self) -> None:
        data = bytes(self._process.readAllStandardOutput())
        if data:
            self._stdout_buffer += self._stdout_decoder.decode(data)
            self._drain_buffer("stdout")

    def _read_stderr(self) -> None:
        data = bytes(self._process.readAllStandardError())
        if data:
            self._stderr_buffer += self._stderr_decoder.decode(data)
            self._drain_buffer("stderr")

    def _drain_buffer(self, stream: str) -> None:
        if stream == "stdout":
            buffer = self._stdout_buffer
        else:
            buffer = self._stderr_buffer
        while "\n" in buffer:
            line, buffer = buffer.split("\n", 1)
            self._emit_line(stream, line.rstrip("\r"))
        if stream == "stdout":
            self._stdout_buffer = buffer
        else:
            self._stderr_buffer = buffer

    def _emit_line(self, stream: str, line: str) -> None:
        self.line.emit(stream, line)

    def _flush_buffers(self) -> None:
        for stream in ("stdout", "stderr"):
            decoder = self._stdout_decoder if stream == "stdout" else self._stderr_decoder
            buffer = self._stdout_buffer if stream == "stdout" else self._stderr_buffer
            buffer += decoder.decode(b"", final=True)
            # Emit any complete lines first, then a trailing fragment.
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                self._emit_line(stream, line.rstrip("\r"))
            if buffer:
                self._emit_line(stream, buffer.rstrip("\r"))
            if stream == "stdout":
                self._stdout_buffer = ""
            else:
                self._stderr_buffer = ""

    # ------------------------------------------------------------------ lifecycle
    def _on_qprocess_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._report_failure("yt-dlp could not be started. Check the executable path in Settings.")
            # QProcess does not emit finished() when the program fails to
            # start, so synthesise a terminal event to keep lifecycle uniform.
            self._finalise(-1, QProcess.ExitStatus.CrashExit)
        elif error == QProcess.ProcessError.Crashed and not self.termination_requested:
            self.failed.emit("The process crashed unexpectedly.")

    def _report_failure(self, message: str) -> None:
        if self._failure_reported:
            return
        self._failure_reported = True
        self.failed.emit(message)

    def _on_qprocess_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        self._finalise(exit_code, exit_status)

    def _finalise(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        if self._finished:
            return
        self._finished = True
        if self._timeout_timer is not None:
            self._timeout_timer.stop()
        self._read_stdout()
        self._read_stderr()
        self._flush_buffers()
        status = "normal" if exit_status == QProcess.ExitStatus.NormalExit else "crashed"
        if self._process.error() == QProcess.ProcessError.FailedToStart:
            # QProcess does not emit finished() when it fails to start.
            status = "failed_to_start"
            exit_code = -1
        logger.info(
            "Process finished",
            extra={"event": "process.finished", "task_id": self.key, "exit_code": int(exit_code)},
        )
        self.finished.emit(int(exit_code), status)


def _kill_windows_tree(pid: int) -> None:  # pragma: no cover - Windows only
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            timeout=5,
            check=False,
            creationflags=creationflags,
        )
    except (OSError, subprocess.SubprocessError):
        logger.debug("taskkill fallback failed", exc_info=True)


class ProcessManager(QObject):
    """Registry and lifecycle owner for all ManagedProcess instances."""

    process_finished = Signal(str, int, str)   # key, exit code, status
    process_start_failed = Signal(str, str)    # key, message

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._processes: dict[str, ManagedProcess] = {}
        self._shutting_down = False

    @property
    def supports_pause(self) -> bool:
        return _SUPPORTS_PAUSE

    def start(
        self,
        key: str,
        program: str,
        args: Sequence[str],
        *,
        timeout_ms: int | None = None,
        env: dict[str, str] | None = None,
        working_directory: str | None = None,
    ) -> ManagedProcess:
        if self._shutting_down:
            raise ProcessStartError("The application is shutting down.")
        existing = self._processes.get(key)
        if existing is not None and existing.is_running():
            raise ProcessStartError(f"A process with key '{key}' is already running.")
        if existing is not None:
            self._discard(key)
        if not program or not str(program).strip():
            raise ProcessStartError("No executable path was provided.")
        process = ManagedProcess(
            key,
            program,
            list(args),
            parent=self,
            timeout_ms=timeout_ms,
            env=env,
            working_directory=working_directory,
        )
        self._processes[key] = process
        process.finished.connect(lambda code, status, k=key: self._on_finished(k, code, status))
        process.failed.connect(lambda message, k=key: self.process_start_failed.emit(k, redact_text(message)))
        process.start()
        return process

    def _on_finished(self, key: str, code: int, status: str) -> None:
        self.process_finished.emit(key, code, status)
        self._discard(key)

    def _discard(self, key: str) -> None:
        process = self._processes.pop(key, None)
        if process is not None:
            process.deleteLater()

    def get(self, key: str) -> ManagedProcess | None:
        process = self._processes.get(key)
        if process is not None and not process.is_running() and process._finished:
            return None
        return process

    def is_running(self, key: str) -> bool:
        process = self._processes.get(key)
        return bool(process is not None and process.is_running())

    def active_keys(self) -> list[str]:
        return [key for key, proc in self._processes.items() if proc.is_running()]

    def suspend(self, key: str) -> bool:
        process = self._processes.get(key)
        return bool(process is not None and process.suspend())

    def resume(self, key: str) -> bool:
        process = self._processes.get(key)
        return bool(process is not None and process.resume())

    def terminate(self, key: str, *, grace_ms: int = 4000) -> bool:
        process = self._processes.get(key)
        if process is None:
            return False
        process.terminate(grace_ms=grace_ms)
        return True

    def kill(self, key: str) -> bool:
        process = self._processes.get(key)
        if process is None:
            return False
        process.kill()
        return True

    def terminate_all(self, *, grace_ms: int = 2000) -> None:
        """Terminate every running process; intended for application shutdown."""

        self._shutting_down = True
        running = [proc for proc in self._processes.values() if proc.is_running()]
        for proc in running:
            proc.termination_requested = True
            proc._signal_terminate()
        deadline = time.monotonic() + max(0.0, grace_ms / 1000.0)
        for proc in running:
            remaining = max(0, int((deadline - time.monotonic()) * 1000))
            if remaining > 0 and proc.is_running():
                proc._process.waitForFinished(remaining)
        for proc in running:
            if proc.is_running():
                proc._signal_kill()
                proc._process.waitForFinished(500)
        for proc in list(self._processes.values()):
            proc._finished = True
            proc.deleteLater()
        self._processes.clear()

    def shutdown(self, *, grace_ms: int = 2000) -> None:
        self.terminate_all(grace_ms=grace_ms)
        self._shutting_down = False


def describe_process_state(process: ManagedProcess) -> dict[str, Any]:
    """Small diagnostic helper used by the diagnostics page."""

    return {
        "key": process.key,
        "program": process.program,
        "args": list(process.args),
        "running": process.is_running(),
        "pid": process.process_id(),
        "termination_requested": process.termination_requested,
    }
