"""Application-wide constants and default values.

Only immutable configuration lives here. User-editable values are owned by
:class:`ytdl_studio.services.settings_service.SettingsService`.
"""

from __future__ import annotations

import sys
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as distribution_version
from pathlib import Path

from ytdl_studio._version import __version__ as _DEFAULT_VERSION

APP_NAME = "YTDock"
APP_ID = "com.ytdock.YTDock"
APP_SLUG = "ytdock"
APP_ORG = "YTDock"
APP_PUBLISHER = "YTDock Contributors"
APP_COPYRIGHT = "Copyright (c) 2026 YTDock Contributors"
APP_DESCRIPTION = "A desktop interface for yt-dlp"
APP_URL = "https://github.com/m-mohammad-d/ytDock"
DISTRIBUTION_NAME = "ytdock"
MACOS_MIN_VERSION = "13.0"

# Environment variables used by tests and portable installs to redirect all
# writable application data to an isolated directory. Legacy YTDL_STUDIO_*
# names remain accepted as fallbacks for existing development profiles.
DATA_DIR_ENV = "YTDOCK_DATA_DIR"
CACHE_DIR_ENV = "YTDOCK_CACHE_DIR"
DOWNLOAD_DIR_ENV = "YTDOCK_DOWNLOAD_DIR"
LEGACY_DATA_DIR_ENV = "YTDL_STUDIO_DATA_DIR"
LEGACY_CACHE_DIR_ENV = "YTDL_STUDIO_CACHE_DIR"
LEGACY_DOWNLOAD_DIR_ENV = "YTDL_STUDIO_DOWNLOAD_DIR"

DEFAULT_OUTPUT_TEMPLATE = "%(title)s [%(id)s].%(ext)s"
DEFAULT_FORMAT = "bv*+ba/b"
DEFAULT_AUDIO_FORMAT = "mp3"
DEFAULT_AUDIO_QUALITY = "0"
SUPPORTED_AUDIO_FORMATS = ("mp3", "m4a", "flac", "wav", "opus", "aac", "vorbis", "alac", "best")
SUPPORTED_CONTAINERS = ("mp4", "mkv", "webm", "mov", "avi", "flv")
SUPPORTED_SUBTITLE_FORMATS = ("srt", "vtt", "ass", "lrc", "ttml", "json3", "srv1", "srv2", "srv3")

# Files that PyInstaller and our own tooling may bundle next to the app.
BUNDLED_YTDLP_NAMES = ("yt-dlp", "yt-dlp.exe", "yt-dlp_linux", "yt-dlp_macos")
BUNDLED_FFMPEG_NAMES = ("ffmpeg", "ffmpeg.exe")
BUNDLED_FFPROBE_NAMES = ("ffprobe", "ffprobe.exe")

MAX_LOG_LINE_LENGTH = 16_000


def _resolve_app_version() -> str:
    """Resolve the runtime version from a frozen build, package metadata, or source."""

    bundle_dir = getattr(sys, "_MEIPASS", None)
    if bundle_dir:
        try:
            value = (Path(bundle_dir) / "build_version.txt").read_text(encoding="utf-8").strip()
        except OSError:
            pass
        else:
            if value:
                return value
    try:
        return distribution_version(DISTRIBUTION_NAME)
    except PackageNotFoundError:
        return _DEFAULT_VERSION


APP_VERSION = _resolve_app_version()


def project_root() -> Path:
    """Return the repository root when running from a source checkout."""

    here = Path(__file__).resolve()
    candidate = here.parents[3]
    if (candidate / "pyproject.toml").exists():
        return candidate
    return here.parent


def resource_path(*parts: str) -> Path:
    """Locate a packaged resource in source and frozen (PyInstaller) modes."""

    relative = Path(*parts)
    candidates: list[Path] = []
    bundle_dir = getattr(sys, "_MEIPASS", None)
    if bundle_dir:
        base = Path(bundle_dir)
        candidates.append(base / relative)
        candidates.append(base / "assets" / relative)
        candidates.append(base / "ytdl_studio" / "resources" / relative)
    candidates.append(Path(__file__).resolve().parents[1] / "resources" / relative)
    candidates.append(project_root() / "assets" / relative)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[-1]
