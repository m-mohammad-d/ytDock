"""Structured, rotating, credential-redacting file logging."""

from __future__ import annotations

import json
import logging
import logging.handlers
import sys
from datetime import UTC, datetime
from pathlib import Path

from ytdl_studio.utils.redaction import redact_text

_CONFIGURED_PATH: Path | None = None


class JsonFormatter(logging.Formatter):
    """One JSON object per line, with secrets redacted before serialisation."""

    def format(self, record: logging.LogRecord) -> str:
        message = redact_text(record.getMessage())
        payload: dict[str, object] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": message,
        }
        for key in ("event", "task_id", "url", "exit_code"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = redact_text(str(value))
        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(log_dir: Path, *, level: str = "INFO", console: bool = False) -> Path:
    """Configure the ``ytdl_studio`` logger tree and return the active log file."""

    global _CONFIGURED_PATH
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "ytdl-studio.log"
    root = logging.getLogger("ytdl_studio")
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root.setLevel(numeric_level)
    root.propagate = False

    # Reconfigure cleanly (useful in tests).
    for handler in list(root.handlers):
        root.removeHandler(handler)
        try:
            handler.close()
        except (OSError, ValueError):
            logging.getLogger(__name__).warning("Could not close the previous log handler")

    file_handler = logging.handlers.RotatingFileHandler(
        log_path, maxBytes=2_000_000, backupCount=4, encoding="utf-8", delay=True
    )
    file_handler.setFormatter(JsonFormatter())
    root.addHandler(file_handler)

    if console:
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        root.addHandler(stream)

    _CONFIGURED_PATH = log_path
    return log_path


def get_log_path() -> Path | None:
    return _CONFIGURED_PATH


def set_log_level(level: str) -> None:
    """Adjust the application logger level at runtime."""

    numeric = getattr(logging, str(level).upper(), logging.INFO)
    logging.getLogger("ytdl_studio").setLevel(numeric)


def tail_log_lines(log_dir: Path, *, max_lines: int = 400) -> list[str]:
    """Read the most recent lines from the active log for the Diagnostics UI."""

    path = log_dir / "ytdl-studio.log"
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            lines = handle.readlines()
    except OSError:
        return []
    return [line.rstrip("\n") for line in lines[-max_lines:]]
