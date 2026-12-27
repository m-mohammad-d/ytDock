"""Typed, persistent application settings with in-memory secret handling."""

from __future__ import annotations

import copy
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from ytdl_studio.core.config import (
    DEFAULT_AUDIO_FORMAT,
    DEFAULT_AUDIO_QUALITY,
    DEFAULT_FORMAT,
    DEFAULT_OUTPUT_TEMPLATE,
)
from ytdl_studio.core.exceptions import ValidationError
from ytdl_studio.database.repositories.settings import SettingsRepository
from ytdl_studio.engine.options import (
    MEMORY_ONLY_KEYS,
    SPECS_BY_KEY,
    clean_advanced_values,
)

logger = logging.getLogger(__name__)


def build_default_settings(default_download_dir: Path) -> dict[str, Any]:
    """Default values for every persisted setting key."""

    return {
        "download.directory": str(default_download_dir),
        "download.temp_directory": "",
        "download.max_concurrent": 3,
        "download.kind": "Video",
        "download.quality": "Best available",
        "download.ask": False,
        "download.default_format": DEFAULT_FORMAT,
        "download.output_template": DEFAULT_OUTPUT_TEMPLATE,
        "download.audio_format": DEFAULT_AUDIO_FORMAT,
        "download.audio_quality": DEFAULT_AUDIO_QUALITY,
        "download.frame_rate": "",
        "download.video_codec": "",
        "download.audio_codec": "",
        "download.container": "",
        "download.subtitle_languages": "en",
        "download.auto_retry": True,
        "download.max_retries": 3,
        "ui.theme": "dark",
        "ui.language": "en",
        "ui.notifications": True,
        "ui.startup_behavior": "dashboard",
        "ui.last_page": "dashboard",
        "ui.window_geometry": "",
        "engine.ytdlp_path": "",
        "engine.ffmpeg_path": "",
        "engine.ffprobe_path": "",
        "engine.ignore_config": True,
        "updates.check_on_startup": True,
        "updates.auto_update_ytdlp": False,
        "logging.level": "INFO",
        "logging.capture_engine_output": True,
        "advanced.values": {},
        "advanced.extra_args": "",
        "cli.presets": [],
    }


class SettingsService(QObject):
    """Reads and writes settings, caching nothing except session-only secrets.

    Values marked memory-only (passwords, proxy credentials, custom header
    values, netrc commands, API keys) are held in memory for the current
    session and are never written to SQLite.
    """

    changed = Signal(str)

    def __init__(self, repository: SettingsRepository, default_download_dir: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._repo = repository
        self._defaults = build_default_settings(default_download_dir)
        self._session_secrets: dict[str, Any] = {}

    # --------------------------------------------------------------- basic API
    @property
    def defaults(self) -> dict[str, Any]:
        return copy.deepcopy(self._defaults)

    def keys(self) -> list[str]:
        return list(self._defaults.keys())

    def get(self, key: str, default: Any = None) -> Any:
        if key == "advanced.values":
            return self.get_advanced_values()
        fallback = self._defaults.get(key, default)
        raw = self._repo.get(key, fallback)
        return self._coerce_for_read(key, raw, fallback)

    def get_str(self, key: str, default: str = "") -> str:
        value = self.get(key, default)
        return "" if value is None else str(value)

    def get_int(self, key: str, default: int = 0) -> int:
        value = self.get(key, default)
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def get_bool(self, key: str, default: bool = False) -> bool:
        value = self.get(key, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)

    def set(self, key: str, value: Any) -> None:
        if key == "advanced.values":
            self.set_advanced_values(value if isinstance(value, dict) else {})
            return
        if key not in self._defaults:
            raise ValidationError(f"Unknown setting: {key}")
        coerced = self._coerce_for_write(key, value)
        previous = self.get(key)
        if previous == coerced:
            return
        self._repo.set(key, coerced)
        self.changed.emit(key)

    def set_many(self, values: Mapping[str, Any]) -> None:
        changed_keys: list[str] = []
        for key, value in values.items():
            if key == "advanced.values":
                self.set_advanced_values(value if isinstance(value, dict) else {})
                changed_keys.append(key)
                continue
            if key not in self._defaults:
                raise ValidationError(f"Unknown setting: {key}")
            coerced = self._coerce_for_write(key, value)
            if self.get(key) == coerced:
                continue
            self._repo.set(key, coerced)
            changed_keys.append(key)
        for key in changed_keys:
            self.changed.emit(key)

    def reset(self, keys: list[str] | None = None) -> None:
        targets = keys if keys is not None else [k for k in self._defaults if k not in {"ui.last_page", "ui.window_geometry"}]
        changed_keys: list[str] = []
        for key in targets:
            if key not in self._defaults:
                continue
            if key == "advanced.values":
                self._session_secrets.clear()
            default = copy.deepcopy(self._defaults[key])
            if self.get(key) != default:
                self._repo.set(key, default)
                changed_keys.append(key)
        for key in changed_keys:
            self.changed.emit(key)

    # ----------------------------------------------------------- advanced values
    @property
    def has_session_secrets(self) -> bool:
        return bool(self._session_secrets)

    def get_advanced_values(self) -> dict[str, Any]:
        stored = self._repo.get("advanced.values", {}) or {}
        merged = dict(stored) if isinstance(stored, dict) else {}
        merged.update(self._session_secrets)
        return clean_advanced_values(merged)

    def set_advanced_values(self, values: Mapping[str, Any]) -> None:
        cleaned = clean_advanced_values(dict(values))
        session_secrets: dict[str, Any] = {}
        persisted: dict[str, Any] = {}
        for key, value in cleaned.items():
            spec = SPECS_BY_KEY.get(key)
            if spec is None:
                continue
            if key in MEMORY_ONLY_KEYS or (key == "proxy" and "@" in str(value)):
                session_secrets[key] = value
            else:
                persisted[key] = value
        previous_public = self._repo.get("advanced.values", {}) or {}
        if previous_public != persisted:
            self._repo.set("advanced.values", persisted)
        self._session_secrets = session_secrets
        self.changed.emit("advanced.values")

    def clear_session_secrets(self) -> None:
        if not self._session_secrets:
            return
        self._session_secrets.clear()
        self.changed.emit("advanced.values")

    def get_advanced_secret_keys(self) -> list[str]:
        return sorted(self._session_secrets.keys())

    # ---------------------------------------------------------------- coercion
    def _coerce_for_read(self, key: str, raw: Any, fallback: Any) -> Any:
        if raw is None:
            return copy.deepcopy(fallback)
        try:
            if isinstance(fallback, bool):
                return bool(raw)
            if isinstance(fallback, int) and not isinstance(fallback, bool):
                return int(raw)
            if isinstance(fallback, str):
                return str(raw)
            if isinstance(fallback, dict):
                return dict(raw) if isinstance(raw, dict) else copy.deepcopy(fallback)
            if isinstance(fallback, list):
                return list(raw) if isinstance(raw, (list, tuple)) else copy.deepcopy(fallback)
        except (TypeError, ValueError):
            return copy.deepcopy(fallback)
        return raw

    def _coerce_for_write(self, key: str, value: Any) -> Any:
        fallback = self._defaults[key]
        try:
            if isinstance(fallback, bool):
                return bool(value)
            if isinstance(fallback, int) and not isinstance(fallback, bool):
                result = int(value)
                if key == "download.max_concurrent":
                    result = max(1, min(10, result))
                elif key == "download.max_retries":
                    result = max(0, min(20, result))
                return result
            if isinstance(fallback, str):
                result = "" if value is None else str(value)
                if key == "advanced.extra_args":
                    from ytdl_studio.utils.redaction import contains_credentials
                    from ytdl_studio.utils.validation import parse_argument_string
                    if contains_credentials(parse_argument_string(result)):
                        raise ValidationError("Use session authentication instead of saving credentials in arguments.")
                if key == "logging.level" and result.upper() not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
                    raise ValidationError("Logging level must be DEBUG, INFO, WARNING, or ERROR.")
                if key == "ui.theme" and result not in {"dark", "light", "system"}:
                    raise ValidationError("Theme must be dark, light, or system.")
                if key == "ui.startup_behavior" and result not in {"dashboard", "new_download", "queue", "history", "last"}:
                    raise ValidationError("Startup page must be dashboard, new_download, queue, history, or last.")
                return result
            if isinstance(fallback, dict):
                if not isinstance(value, dict):
                    raise ValidationError(f"Setting {key} requires an object value.")
                return copy.deepcopy(dict(value))
            if isinstance(fallback, list):
                if not isinstance(value, (list, tuple)):
                    raise ValidationError(f"Setting {key} requires a list value.")
                return copy.deepcopy(list(value))
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"Invalid value for setting {key}: {value!r}") from exc
        return value
