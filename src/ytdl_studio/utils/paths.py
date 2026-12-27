"""Platform-aware writable path resolution."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from ytdl_studio.core.config import APP_SLUG, DATA_DIR_ENV


def _env_path(name: str) -> Path | None:
    value = os.environ.get(name, "").strip()
    return Path(value).expanduser() if value else None


def default_data_dir() -> Path:
    override = _env_path(DATA_DIR_ENV)
    if override:
        return override
    if sys.platform == "win32":
        base = _env_path("APPDATA") or (Path.home() / "AppData" / "Roaming")
        return base / "YTDLStudio"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "YTDL Studio"
    base = _env_path("XDG_DATA_HOME") or (Path.home() / ".local" / "share")
    return base / APP_SLUG


def default_cache_dir() -> Path:
    override = _env_path("YTDL_STUDIO_CACHE_DIR")
    if override:
        return override
    if sys.platform == "win32":
        base = _env_path("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        return base / "YTDLStudio" / "cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "YTDL Studio"
    base = _env_path("XDG_CACHE_HOME") or (Path.home() / ".cache")
    return base / APP_SLUG


def default_download_dir() -> Path:
    """Best-effort XDG-aware downloads directory (without requiring Qt)."""

    override = _env_path("YTDL_STUDIO_DOWNLOAD_DIR")
    if override:
        return override
    if sys.platform == "win32":
        userprofile = _env_path("USERPROFILE") or Path.home()
        return userprofile / "Downloads" / "YTDL Studio"
    if sys.platform == "darwin":
        return Path.home() / "Downloads" / "YTDL Studio"
    # Honour XDG user dirs if configured.
    config_home = _env_path("XDG_CONFIG_HOME") or (Path.home() / ".config")
    user_dirs = config_home / "user-dirs.dirs"
    try:
        for line in user_dirs.read_text(encoding="utf-8").splitlines():
            if line.startswith("XDG_DOWNLOAD_DIR="):
                raw = line.split("=", 1)[1].strip().strip('"')
                raw = raw.replace("$HOME", str(Path.home()))
                return Path(raw) / "YTDL Studio"
    except OSError:
        pass
    return Path.home() / "Downloads" / "YTDL Studio"


@dataclass(frozen=True)
class AppPaths:
    """All writable locations used by the application."""

    data_dir: Path
    cache_dir: Path
    download_dir: Path

    @classmethod
    def resolve(cls) -> "AppPaths":
        return cls(
            data_dir=default_data_dir(),
            cache_dir=default_cache_dir(),
            download_dir=default_download_dir(),
        )

    @property
    def database_path(self) -> Path:
        return self.data_dir / "ytdl-studio.db"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def thumbnail_dir(self) -> Path:
        return self.cache_dir / "thumbnails"

    def ensure(self) -> "AppPaths":
        for directory in (self.data_dir, self.cache_dir, self.log_dir, self.thumbnail_dir, self.download_dir):
            directory.mkdir(parents=True, exist_ok=True)
        return self
