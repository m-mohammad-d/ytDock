"""Application bootstrap: argument handling, Qt setup, and lifecycle."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
import traceback
from dataclasses import dataclass, field

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from ytdl_studio.core.application import ApplicationContext
from ytdl_studio.core.config import (
    APP_DESCRIPTION,
    APP_NAME,
    APP_ORG,
    APP_SLUG,
    APP_VERSION,
    DATA_DIR_ENV,
    resource_path,
)

logger = logging.getLogger(__name__)


@dataclass
class LaunchOptions:
    version: bool = False
    diagnostics: bool = False
    data_dir: str = ""
    qt_args: list[str] = field(default_factory=list)


def parse_launch_args(args: list[str]) -> LaunchOptions:
    """Parse YTDL Studio flags while leaving Qt arguments (``-platform`` …) intact."""

    parser = argparse.ArgumentParser(
        prog=APP_SLUG,
        description=f"{APP_NAME} — {APP_DESCRIPTION}.",
        add_help=True,
    )
    parser.add_argument("--version", action="store_true", help="Print the application version and exit.")
    parser.add_argument(
        "--diagnostics", action="store_true",
        help="Detect engines, print environment diagnostics, and exit without opening a window.",
    )
    parser.add_argument(
        "--data-dir", default="", metavar="PATH",
        help="Use PATH for the database, logs, and settings (sets YTDL_STUDIO_DATA_DIR).",
    )
    known, unknown = parser.parse_known_args(args)
    return LaunchOptions(
        version=bool(known.version),
        diagnostics=bool(known.diagnostics),
        data_dir=str(known.data_dir or ""),
        qt_args=list(unknown),
    )


def _apply_data_dir(data_dir: str) -> None:
    if data_dir.strip():
        resolved = os.path.abspath(os.path.expanduser(data_dir.strip()))
        os.environ[DATA_DIR_ENV] = resolved


def _configure_qt_app(qt_app: QApplication, name: str = APP_NAME) -> None:
    qt_app.setApplicationName(name)
    qt_app.setApplicationDisplayName(APP_NAME)
    qt_app.setOrganizationName(APP_ORG)
    qt_app.setOrganizationDomain("ytdl-studio.local")
    qt_app.setApplicationVersion(APP_VERSION)
    try:
        qt_app.setDesktopFileName(APP_SLUG)
    except (AttributeError, RuntimeError):
        logger.debug("Desktop file name unavailable")
    icon_path = resource_path("icon.png")
    if icon_path.is_file():
        qt_app.setWindowIcon(QIcon(str(icon_path)))


def _run_diagnostics(timeout_seconds: float = 15.0) -> int:
    """Detect engines in a headless event loop and print a diagnostics report."""

    qt_app = QCoreApplication.instance() or QCoreApplication([sys.argv[0]])
    context = ApplicationContext()
    context.refresh_engines()
    deadline = time.monotonic() + timeout_seconds
    # Give probes a tick to register as running, then wait for both engines.
    started = time.monotonic()
    while time.monotonic() < deadline:
        qt_app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
        probing = context.ytdlp.is_probing or context.ffmpeg.is_probing
        if not probing and time.monotonic() - started > 0.25:
            break
        time.sleep(0.02)
    qt_app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
    print(context.diagnostics_text())
    context.shutdown()
    return 0


def _install_exception_hook(window) -> None:
    """Log uncaught exceptions and keep the GUI alive with a readable message."""

    def hook(exc_type, exc_value, exc_tb) -> None:  # type: ignore[no-untyped-def]
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        from ytdl_studio.utils.redaction import redact_text
        text = redact_text("".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
        logger.error("Uncaught exception\n%s", text, extra={"event": "app.unhandled_exception"})
        try:
            if QApplication.instance() is not None and window.isVisible():
                box = QMessageBox(window)
                box.setWindowTitle("Unexpected error")
                box.setIcon(QMessageBox.Icon.Critical)
                box.setText(f"{APP_NAME} hit an unexpected error, but is still running.")
                box.setInformativeText(redact_text(f"{exc_type.__name__}: {exc_value}"))
                box.setDetailedText(text)
                box.exec()
        except RuntimeError:
            logger.warning("Cannot display error during shutdown")

    sys.excepthook = hook


def run_gui(argv: list[str] | None = None, *, console_logging: bool = False) -> int:
    """Launch the desktop application and return the process exit code."""

    from ytdl_studio.ui.main_window import MainWindow
    from ytdl_studio.ui.theme import ThemeManager

    raw_argv = list(sys.argv if argv is None else argv)
    options = parse_launch_args(raw_argv[1:])
    if options.version:
        print(f"{APP_NAME} {APP_VERSION}")
        return 0
    _apply_data_dir(options.data_dir)
    if options.diagnostics:
        return _run_diagnostics()

    qt_app = QApplication([raw_argv[0] if raw_argv else APP_SLUG, *options.qt_args])
    qt_app.setQuitOnLastWindowClosed(True)
    _configure_qt_app(qt_app)

    context = ApplicationContext(console_logging=console_logging)
    theme = ThemeManager(
        qt_app,
        mode=context.settings.get_str("ui.theme", "dark"),
        cache_dir=context.paths.cache_dir / "ui",
    )
    window = MainWindow(context, theme)
    _install_exception_hook(window)
    window.show()

    qt_app.aboutToQuit.connect(context.shutdown)
    # Start engines and queue processing once the event loop is running so
    # every probe result is delivered to already-connected widgets.
    QTimer.singleShot(0, context.start)

    exit_code = qt_app.exec()
    context.shutdown()
    return int(exit_code)


__all__ = ["LaunchOptions", "parse_launch_args", "run_gui"]
