"""Application-wide constants and default values.

Only immutable configuration lives here. User-editable values are owned by
:class:`ytdl_studio.services.settings_service.SettingsService`.
"""

from __future__ import annotations

from pathlib import Path

APP_NAME = "YTDL Studio"
APP_SLUG = "ytdl-studio"
APP_VERSION = "1.0.0"
APP_ORG = "YTDL Studio"
APP_DESCRIPTION = "A polished desktop front-end for yt-dlp"
APP_URL = "https://github.com/ytdl-studio/ytdl-studio"

# Environment variable used by tests and portable installs to redirect all
# writable application data to an isolated directory.
DATA_DIR_ENV = "YTDL_STUDIO_DATA_DIR"

DEFAULT_OUTPUT_TEMPLATE = "%(title)s [%(id)s].%(ext)s"
DEFAULT_FORMAT = "bestvideo*+bestaudio/best"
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


def project_root() -> Path:
    """Return the repository root when running from a source checkout."""

    here = Path(__file__).resolve()
    candidate = here.parents[3]
    if (candidate / "pyproject.toml").exists():
        return candidate
    return here.parent


def resource_path(*parts: str) -> Path:
    """Locate a packaged resource in source and frozen (PyInstaller) modes."""

    import sys

    relative = Path(*parts)
    candidates: list[Path] = []
    bundle_dir = getattr(sys, "_MEIPASS", None)
    if bundle_dir:
        candidates.append(Path(bundle_dir) / relative)
        candidates.append(Path(bundle_dir) / "assets" / relative)
    candidates.append(Path(__file__).resolve().parents[1] / "resources" / relative)
    candidates.append(project_root() / "assets" / relative)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[-1]
