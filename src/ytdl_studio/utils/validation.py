"""URL, path, and argument parsing helpers.

Nothing in this module executes a shell. User-provided argument strings are
tokenised into lists that are passed directly to ``QProcess``.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from ytdl_studio.core.exceptions import ValidationError

_HTTP_SCHEMES = {"http", "https"}
_PSEUDO_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{1,31}\d*:")
_TOKEN_SPLIT_RE = re.compile(r"\s+")
# Characters that are never valid in a path we hand to the OS or subprocess.
_NUL = "\x00"


def split_urls(text: str) -> tuple[list[str], list[str]]:
    """Split free-form text into candidate URLs.

    Returns ``(valid_urls, invalid_tokens)`` preserving input order and
    removing duplicates. URLs may be separated by newlines, spaces, or tabs.
    """

    valid: list[str] = []
    invalid: list[str] = []
    seen: set[str] = set()
    for token in _TOKEN_SPLIT_RE.split(text.strip()):
        if not token:
            continue
        if is_valid_url(token):
            normalized = normalize_url(token)
            if normalized not in seen:
                seen.add(normalized)
                valid.append(token)
        else:
            invalid.append(token)
    return valid, invalid


def is_valid_url(value: str) -> bool:
    candidate = value.strip()
    if not candidate or any(ch.isspace() for ch in candidate) or _NUL in candidate:
        return False
    if _PSEUDO_SCHEME_RE.match(candidate):
        scheme = candidate.split(":", 1)[0].lower()
        if scheme in _HTTP_SCHEMES:
            return _valid_http_url(candidate)
        # yt-dlp search / extractor shortcuts (ytsearch:, ytsearch10:, ...).
        return "://" not in candidate
    if "://" in candidate:
        return _valid_http_url(candidate)
    return False


def _valid_http_url(candidate: str) -> bool:
    try:
        parts = urlsplit(candidate)
        _ = parts.port
    except ValueError:
        return False
    return parts.scheme.lower() in _HTTP_SCHEMES and bool(parts.hostname)


def normalize_url(value: str) -> str:
    """Canonical form used only for duplicate detection."""

    candidate = value.strip()
    if "://" not in candidate:
        return candidate.lower() if _PSEUDO_SCHEME_RE.match(candidate) else candidate
    try:
        parts = urlsplit(candidate)
        _ = parts.port
    except ValueError:
        return candidate
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        host = f"{host}:{port}"
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((scheme, host, path, parts.query, ""))


def parse_argument_string(text: str) -> list[str]:
    """Tokenise an argument string without invoking a shell.

    Uses POSIX quoting rules on every platform for predictable results.
    Backslashes inside Windows paths should be quoted or use forward slashes.
    """

    if _NUL in text:
        raise ValidationError("Arguments must not contain NUL characters.")
    try:
        tokens = shlex.split(text, posix=True)
    except ValueError as exc:
        raise ValidationError(f"Could not parse arguments: {exc}") from exc
    if any(_NUL in token for token in tokens):
        raise ValidationError("Arguments must not contain NUL characters.")
    return tokens


def parse_cli_command(text: str, executable_names: tuple[str, ...] = ("yt-dlp", "yt-dlp.exe", "yt-dlp_linux", "yt-dlp_macos")) -> list[str]:
    """Parse a user-edited yt-dlp command into an argv list.

    A leading executable token (``yt-dlp`` or the configured executable name)
    is accepted and removed. The returned tokens are always passed to the
    process as a list, never through a shell.
    """

    tokens = parse_argument_string(text)
    if tokens and (tokens[0].lower() in {n.lower() for n in executable_names} or Path(tokens[0]).name.lower() in {n.lower() for n in executable_names}):
        tokens = tokens[1:]
    return tokens


def validate_cli_tokens(tokens: list[str]) -> tuple[bool, str]:
    """Basic structural validation for a custom yt-dlp argv list."""

    if not tokens:
        return False, "Enter at least one yt-dlp argument."
    if any(_NUL in token for token in tokens):
        return False, "Arguments must not contain NUL characters."
    informational = {
        "--version", "-U", "--update", "--help", "-h", "--list-extractors",
        "--extractor-descriptions", "--list-impersonate-targets", "--list-formats",
        "-F", "--list-subs", "--list-thumbnails", "--simulate", "--skip-download",
        "--print", "-O", "--dump-json", "-j", "--dump-single-json", "-J",
        "--print-formats", "--flat-playlist", "--list-plugins", "--list-js-runtimes",
        "--list-impersonate-clients", "--list-extractor-descriptions",
    }
    if any(token in informational for token in tokens):
        return True, ""
    if not any(not token.startswith("-") for token in tokens):
        return False, "No URL or media target was provided. Add a URL or an informational flag such as --version."
    return True, ""


def validate_output_dir(path: str) -> Path:
    """Validate and return an output directory path (not created here)."""

    if not path or not path.strip():
        raise ValidationError("Choose an output directory.")
    if _NUL in path:
        raise ValidationError("The output path contains invalid characters.")
    candidate = Path(path).expanduser()
    if candidate.exists() and not candidate.is_dir():
        raise ValidationError(f"The output path is not a directory: {candidate}")
    try:
        candidate = candidate.resolve()
    except OSError as exc:
        raise ValidationError(f"The output path is not accessible: {exc}") from exc
    return candidate


def ensure_file_argument(path: str, label: str) -> str:
    """Validate that a path refers to an existing file."""

    if _NUL in path or not path.strip():
        raise ValidationError(f"{label} is not set.")
    candidate = Path(path).expanduser()
    if not candidate.is_file():
        raise ValidationError(f"{label} does not exist or is not a file: {candidate}")
    return str(candidate.resolve())
