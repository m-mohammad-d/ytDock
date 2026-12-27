"""Turn yt-dlp diagnostics into clear, actionable error information."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ytdl_studio.utils.redaction import redact_text

_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


@dataclass(frozen=True)
class ErrorInfo:
    code: str
    title: str
    message: str
    hint: str
    retryable: bool
    detail: str


# Order matters: more specific signatures are checked first.
_RULES: tuple[tuple[tuple[str, ...], str, str, str, str, bool], ...] = (
    (
        ("is not a valid url", "unsupported url", "no suitable extractor", "unsupported url"),
        "unsupported_url", "Unsupported link",
        "yt-dlp does not recognize this URL or has no extractor for the site.",
        "Double-check the link, update yt-dlp, or paste a direct media URL.", False,
    ),
    (
        ("no video formats found", "no formats found", "no downloadable formats", "there are no formats"),
        "no_formats", "No formats available",
        "This media does not offer any downloadable formats to yt-dlp.",
        "Refresh the link, check that the media is publicly available, or update yt-dlp and try again.", True,
    ),
    (
        ("n challenge solving failed", "challenge solving failed", "supported javascript runtime",
         "challenge solver", "js runtimes: none", "only images are available"),
        "js_runtime_missing", "JavaScript runtime required",
        "yt-dlp needs a JavaScript runtime to unlock media formats for this site.",
        "Install Deno or Node.js, or configure a JavaScript runtime in Advanced Options → Extractor Configuration, then retry.",
        False,
    ),
    (
        ("requested format is not available", "requested format is not available for this video"),
        "format_unavailable", "Format not available",
        "The selected format or quality is not offered for this media.",
        "Choose “Best available”, refresh the detected formats, or relax the format selector.", False,
    ),
    (
        ("sign in to confirm", "login required", "use --cookies", "cookies-from-browser", "members-only",
         "private video", "this video is private", "restricted video", "video is restricted",
         "requires authentication", "account credentials", "please log in", "authentication"),
        "authentication", "Sign-in required",
        "This media requires an authenticated session or different cookies.",
        "Configure cookies from your browser or a Netscape cookie file in Advanced Options → Authentication.", False,
    ),
    (
        ("not available in your country", "not available in your region", "geo restrict", "geo-restrict",
         "blocked it in your country", "this video is not available from your location"),
        "geo_restricted", "Region restricted",
        "The publisher has restricted this media in your region.",
        "Try a proxy or geo-verification proxy that is permitted to access the content.", False,
    ),
    (
        ("http error 429", "too many requests", "rate limit", "rate-limit"),
        "rate_limited", "Rate limited",
        "The site is temporarily refusing requests from this connection.",
        "Wait a few minutes, lower concurrent downloads, or use cookies/proxy. YTDL Studio can retry automatically.", True,
    ),
    (
        ("http error 410", "expired url", "url has expired", "link has expired", "media url has expired",
         "token has expired", "signature has expired", "download link expired", "content is no longer valid"),
        "expired_url", "Link expired",
        "The media link or its access token has expired.",
        "Refresh the page or inspect the URL again to obtain fresh media links, then retry.", True,
    ),
    (
        ("http error 403", "forbidden", "access denied"),
        "access_denied", "Access denied",
        "The server refused the request (HTTP 403).",
        "Refresh cookies from your browser, update yt-dlp, or try again later.", False,
    ),
    (
        ("http error 5", "internal server error", "bad gateway", "service unavailable", "gateway timeout"),
        "server_error", "Server error",
        "The remote server reported a temporary error.",
        "Retry in a few moments. This is usually temporary.", True,
    ),
    (
        ("video unavailable", "this video is unavailable", "video has been removed", "has been deleted",
         "account associated with this video has been terminated", "content isn't available",
         "content is not available", "this video is no longer available"),
        "unavailable", "Media unavailable",
        "The media was removed, made private, or is otherwise unavailable.",
        "Check the link in a browser. Updating yt-dlp can help if the site changed recently.", False,
    ),
    (
        ("no space left on device", "disk full", "not enough space", "errno 28"),
        "disk_full", "Disk full",
        "There is not enough free space in the output or temporary directory.",
        "Free up disk space or choose a different output/temporary directory in Settings.", False,
    ),
    (
        ("permission denied", "access is denied", "errno 13", "operation not permitted"),
        "permission", "Permission denied",
        "YTDL Studio cannot write to the selected location or execute a required file.",
        "Choose a writable output folder, close files that are in use, or check permissions.", False,
    ),
    (
        ("ffmpeg not found", "ffprobe not found", "ffmpeg and ffprobe not found", "ffmpeg is not installed",
         "postprocessing:", "ffmpeg exited with code", "you have requested merging of multiple formats but ffmpeg"),
        "ffmpeg_missing", "FFmpeg required",
        "This operation needs FFmpeg/FFprobe for merging, conversion, or embedding.",
        "Install FFmpeg or set its path in Settings → Dependencies, or choose a single-file format.", False,
    ),
    (
        ("no such option", "unrecognized arguments", "invalid option", "option requires an argument",
         "invalid argument", "usage: yt-dlp"),
        "invalid_arguments", "Invalid yt-dlp argument",
        "yt-dlp rejected one of the command-line arguments.",
        "Review the command preview and the yt-dlp version's options; remove or correct unsupported flags.", False,
    ),
    (
        ("unable to download webpage", "failed to resolve", "name or service not known", "connection refused",
         "connection reset", "timed out", "timeout", "network is unreachable", "temporary failure in name resolution",
         "urlopen error", "ssl", "proxyerror", "unable to connect", "remote end closed connection",
         "read operation timed out"),
        "network", "Network error",
        "YTDL Studio could not reach the remote server.",
        "Check your internet connection, proxy settings, and firewall. Automatic retry is attempted for transient failures.", True,
    ),
    (
        ("this video is drm protected", "drm protected", "drm"),
        "drm", "DRM protected",
        "This media is protected by Digital Rights Management and cannot be downloaded by yt-dlp.",
        "Use a source that is not DRM-protected.", False,
    ),
    (
        ("age-restricted", "age restricted", "confirm your age"),
        "age_restricted", "Age restricted",
        "This media requires an age-verified signed-in session.",
        "Provide cookies from a signed-in browser in Advanced Options → Authentication.", False,
    ),
)

_HTTP_STATUS_RE = re.compile(r"HTTP Error (\d{3})", re.IGNORECASE)
_BRACKETED_ERROR_RE = re.compile(r"^(?:ERROR:\s*)?\[[^\]]+\]\s*(.+)$")


def clean_diagnostic(text: str, *, max_chars: int = 4000) -> str:
    """Strip ANSI sequences, redact secrets, and bound stored diagnostics."""

    cleaned = _ANSI_RE.sub("", text or "").replace("\r", "")
    cleaned = redact_text(cleaned).strip()
    if len(cleaned) > max_chars:
        cleaned = "…" + cleaned[-max_chars:]
    return cleaned


def extract_error_line(lines: list[str]) -> str:
    """Pick the most useful error line from collected stderr/stdout."""

    error_lines = [line.strip() for line in lines if line.strip().startswith("ERROR:")]
    if error_lines:
        return error_lines[-1]
    lowered = [line.strip() for line in lines if "error" in line.lower()]
    if lowered:
        return lowered[-1]
    non_empty = [line.strip() for line in lines if line.strip()]
    return non_empty[-1] if non_empty else ""


def classify_error(raw_text: str, *, exit_code: int | None = None, timed_out: bool = False) -> ErrorInfo:
    """Classify raw yt-dlp diagnostics into an actionable, redacted error."""

    detail = clean_diagnostic(raw_text)
    haystack = detail.lower()
    if timed_out:
        return ErrorInfo(
            code="timeout",
            title="Operation timed out",
            message="yt-dlp did not finish within the allowed time.",
            hint="Check your connection or proxy, then try again.",
            retryable=True,
            detail=detail or "The process was terminated after timing out.",
        )

    for needles, code, title, message, hint, retryable in _RULES:
        if any(needle in haystack for needle in needles):
            return ErrorInfo(code=code, title=title, message=message, hint=hint, retryable=retryable, detail=detail)

    status_match = _HTTP_STATUS_RE.search(detail)
    if status_match:
        status = int(status_match.group(1))
        if status == 429 or 500 <= status <= 599:
            return ErrorInfo(
                code="rate_limited" if status == 429 else "server_error",
                title="Server temporarily unavailable",
                message=f"The remote server returned HTTP {status}.",
                hint="Retry in a few moments; this is often temporary.",
                retryable=True,
                detail=detail,
            )
        return ErrorInfo(
            code="http_error", title=f"HTTP {status} error",
            message=f"The remote server rejected the request (HTTP {status}).",
            hint="Check the link, refresh cookies, or update yt-dlp.", retryable=False, detail=detail,
        )

    if exit_code is not None and exit_code != 0 and not detail:
        detail = f"yt-dlp exited with code {exit_code} without an error message."

    return ErrorInfo(
        code="download_failed",
        title="Download failed",
        message="yt-dlp reported an error while processing this download.",
        hint="Open the task log for details. Updating yt-dlp often fixes extractor changes.",
        retryable=False,
        detail=detail or f"yt-dlp exited with code {exit_code}.",
    )
