"""Metadata extraction via ``yt-dlp --dump-single-json``.

All information comes from yt-dlp's own JSON output; the application never
scrapes websites. Extraction is fully asynchronous through QProcess.
"""

from __future__ import annotations

import json
import logging
import math
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from ytdl_studio.core.exceptions import YtdlStudioError
from ytdl_studio.downloads.subtitles import (
    SubtitleTrack,
    parse_subtitle_tracks,
    subtitle_formats_from_raw,
)
from ytdl_studio.engine.argument_builder import BuildContext, build_metadata_args
from ytdl_studio.engine.error_classifier import (
    ErrorInfo,
    classify_error,
    extract_error_line,
)
from ytdl_studio.engine.process_manager import ProcessManager
from ytdl_studio.engine.yt_dlp_manager import YtDlpManager
from ytdl_studio.utils.redaction import redact_text

logger = logging.getLogger(__name__)

_MAX_METADATA_BYTES = 64 * 1024 * 1024
_METADATA_CACHE_TTL_SECONDS = 600.0
_METADATA_CACHE_MAX_ENTRIES = 32


def _safe_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        text = str(value).strip()
        if not text or text.lower() in {"na", "n/a", "none", "null"}:
            return None
        return int(float(text))
    except (OverflowError, ValueError, TypeError):
        return None


def _safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        text = str(value).strip()
        if not text or text.lower() in {"na", "n/a", "none", "null"}:
            return None
        result = float(text)
        return None if not math.isfinite(result) else result
    except (OverflowError, ValueError, TypeError):
        return None


def _safe_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value)


def _format_date(value: Any) -> str:
    text = _safe_str(value).strip()
    if len(text) == 8 and text.isdigit():
        return f"{text[0:4]}-{text[4:6]}-{text[6:8]}"
    return text


@dataclass(frozen=True)
class FormatInfo:
    format_id: str
    ext: str
    resolution: str
    width: int | None
    height: int | None
    fps: float | None
    vcodec: str
    acodec: str
    filesize: int | None
    tbr: float | None
    abr: float | None
    vbr: float | None
    note: str
    protocol: str
    audio_channels: int | None
    language: str
    dynamic_range: str
    format_note: str
    container: str
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @property
    def has_video(self) -> bool:
        return self.vcodec.lower() not in {"", "none", "unknown"} or self.height is not None

    @property
    def has_audio(self) -> bool:
        return self.acodec.lower() not in {"", "none", "unknown"}

    @property
    def is_combined(self) -> bool:
        return self.has_video and self.has_audio

    @property
    def is_video_only(self) -> bool:
        return self.has_video and not self.has_audio

    @property
    def is_audio_only(self) -> bool:
        return self.has_audio and not self.has_video

    @property
    def bitrate(self) -> float | None:
        """Best available bitrate estimate in kbps (audio, video, then total)."""

        return self.abr if self.abr is not None else (self.vbr if self.vbr is not None else self.tbr)

    @property
    def kind(self) -> str:
        if self.is_combined:
            return "Video + Audio"
        if self.has_video:
            return "Video only"
        if self.has_audio:
            return "Audio only"
        return "Unknown"

    @property
    def resolution_label(self) -> str:
        if not self.has_video:
            return "Audio only"
        if self.height:
            return f"{self.height}p"
        return self.resolution or "Video"

    @property
    def vcodec_label(self) -> str:
        return "—" if self.vcodec.lower() in {"", "none", "unknown"} else self.vcodec

    @property
    def acodec_label(self) -> str:
        return "—" if self.acodec.lower() in {"", "none", "unknown"} else self.acodec


def _parse_format(raw: dict[str, Any]) -> FormatInfo:
    vcodec = _safe_str(raw.get("vcodec"), "none") or "none"
    acodec = _safe_str(raw.get("acodec"), "none") or "none"
    width = _safe_int(raw.get("width"))
    height = _safe_int(raw.get("height"))
    resolution = _safe_str(raw.get("resolution")).strip()
    if not resolution:
        if vcodec.lower() == "none" and acodec.lower() != "none":
            resolution = "audio only"
        elif width and height:
            resolution = f"{width}x{height}"
    filesize = _safe_int(raw.get("filesize"))
    if filesize is None:
        filesize = _safe_int(raw.get("filesize_approx"))
    if filesize is not None and filesize <= 0:
        filesize = None
    return FormatInfo(
        format_id=_safe_str(raw.get("format_id")),
        ext=_safe_str(raw.get("ext")),
        resolution=resolution,
        width=width,
        height=height,
        fps=_safe_float(raw.get("fps")),
        vcodec=vcodec,
        acodec=acodec,
        filesize=filesize,
        tbr=_safe_float(raw.get("tbr")),
        abr=_safe_float(raw.get("abr")),
        vbr=_safe_float(raw.get("vbr")),
        note=_safe_str(raw.get("note")),
        protocol=_safe_str(raw.get("protocol")),
        audio_channels=_safe_int(raw.get("audio_channels")),
        language=_safe_str(raw.get("language")),
        dynamic_range=_safe_str(raw.get("dynamic_range")),
        format_note=_safe_str(raw.get("format_note")),
        container=_safe_str(raw.get("container")),
        raw=dict(raw),
    )


@dataclass(frozen=True)
class MetadataEntry:
    index: int
    media_id: str
    title: str
    url: str
    duration: float | None
    uploader: str
    thumbnail_url: str
    channel: str = ""
    availability: str = ""
    is_unavailable: bool = False
    unavailable_reason: str = ""
    estimated_size: int | None = None
    subtitle_tracks: tuple[SubtitleTrack, ...] = ()
    subtitle_formats: tuple[str, ...] = ()

    @property
    def video_id(self) -> str:
        return self.media_id

    @property
    def uploader_label(self) -> str:
        return self.uploader or self.channel or "—"

    @property
    def availability_label(self) -> str:
        if self.is_unavailable:
            return self.unavailable_reason or "Unavailable"
        return (self.availability or "available").replace("_", " ").title()

    @property
    def display_title(self) -> str:
        return self.title or self.media_id or f"Item {self.index}"


@dataclass(frozen=True)
class MediaMetadata:
    request_url: str
    webpage_url: str
    media_id: str
    title: str
    extractor: str
    extractor_key: str
    uploader: str
    channel: str
    duration: float | None
    thumbnail_url: str
    description: str
    upload_date: str
    view_count: int | None
    like_count: int | None
    is_playlist: bool
    playlist_count: int | None
    formats: tuple[FormatInfo, ...]
    subtitle_languages: tuple[str, ...]
    automatic_caption_languages: tuple[str, ...]
    entries: tuple[MetadataEntry, ...]
    live_status: str
    age_limit: int | None
    availability: str
    webpage_domain: str
    subtitle_tracks: tuple[SubtitleTrack, ...] = ()
    subtitle_formats: tuple[str, ...] = ()
    playlist_count_reported: int | None = None
    playlist_mismatch: bool = False
    metadata_issues: tuple[str, ...] = ()
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @property
    def video_id(self) -> str:
        return self.media_id

    @property
    def entry_by_index(self) -> dict[int, MetadataEntry]:
        return {entry.index: entry for entry in self.entries}

    @property
    def has_manual_subtitles(self) -> bool:
        return any(track.is_manual for track in self.subtitle_tracks)

    @property
    def has_automatic_captions(self) -> bool:
        return any(track.is_automatic for track in self.subtitle_tracks)

    @property
    def metadata_incomplete(self) -> bool:
        return bool(self.metadata_issues or self.playlist_mismatch)

    @property
    def platform_label(self) -> str:
        if self.extractor_key and self.extractor and self.extractor.lower() != self.extractor_key.lower():
            return f"{self.extractor_key} ({self.extractor})"
        return self.extractor_key or self.extractor or "Unknown"

    @property
    def all_subtitle_languages(self) -> tuple[str, ...]:
        seen: list[str] = []
        for lang in (*self.subtitle_languages, *self.automatic_caption_languages):
            if lang not in seen:
                seen.append(lang)
        return tuple(seen)

    @property
    def uploader_label(self) -> str:
        return self.uploader or self.channel or "—"

    @property
    def duration_label(self) -> str:
        from ytdl_studio.utils.formatting import format_duration

        return format_duration(self.duration)

    @property
    def view_count_label(self) -> str:
        from ytdl_studio.utils.formatting import format_count

        return format_count(self.view_count)

    @property
    def kind_label(self) -> str:
        if self.is_playlist:
            return f"Playlist · {self.playlist_count or len(self.entries) or '?'} items"
        return "Single media"

    @classmethod
    def from_ytdlp(cls, data: dict[str, Any], request_url: str) -> MediaMetadata:
        if not isinstance(data, dict):
            raise TypeError("yt-dlp returned an unexpected metadata structure.")
        raw_entries = data.get("entries")
        entries: list[MetadataEntry] = []
        is_playlist = data.get("_type") in {"playlist", "multi_video"}
        issues: list[str] = []
        malformed_entries = 0
        parent_webpage = _safe_str(
            data.get("webpage_url") or data.get("original_url") or request_url
        ).strip()
        if isinstance(raw_entries, list):
            if raw_entries and data.get("_type") not in {"video", "url"}:
                is_playlist = True
            for position, entry in enumerate(raw_entries, start=1):
                if not isinstance(entry, dict):
                    malformed_entries += 1
                    continue
                entry_webpage = _safe_str(
                    entry.get("webpage_url") or entry.get("original_url")
                ).strip()
                if entry_webpage and entry_webpage == parent_webpage:
                    entry_webpage = ""
                raw_entry_url = _safe_str(entry.get("url")).strip()
                media_id = _safe_str(entry.get("id")).strip()
                if raw_entry_url.startswith(("http://", "https://")):
                    entry_url = raw_entry_url
                elif raw_entry_url and not raw_entry_url.startswith(("http://", "https://")):
                    # Flat YouTube entries may expose a bare video ID or a
                    # relative URL. Prefer a direct watch URL when we know it.
                    extractor_hint = _safe_str(entry.get("ie_key") or entry.get("extractor_key") or entry.get("extractor")).lower()
                    if media_id and "youtube" in extractor_hint:
                        entry_url = f"https://www.youtube.com/watch?v={media_id}"
                    else:
                        entry_url = entry_webpage or raw_entry_url
                else:
                    entry_url = entry_webpage or raw_entry_url
                raw_title = entry.get("title")
                title = _safe_str(raw_title, "[Untitled]")
                if not str(raw_title or "").strip():
                    title = "[Untitled]"
                availability = _safe_str(entry.get("availability")).strip().lower()
                lowered_title = title.strip().lower()
                unavailable_title = lowered_title in {
                    "[deleted video]", "[private video]", "[unavailable video]",
                    "deleted video", "private video", "unavailable video",
                }
                unavailable_availability = availability in {
                    "private", "unavailable", "premium_only", "subscriber_only",
                    "needs_auth", "needs_auth_subscription",
                }
                missing_identity = not media_id and not entry_url
                is_unavailable = bool(
                    entry.get("is_unavailable")
                    or unavailable_title
                    or unavailable_availability
                    or missing_identity
                )
                reason = ""
                if unavailable_title:
                    reason = title.strip("[]")
                elif unavailable_availability:
                    reason = availability.replace("_", " ").title()
                elif missing_identity:
                    reason = "Missing video ID and URL"
                thumbnail = _safe_str(entry.get("thumbnail")).strip()
                if not thumbnail:
                    thumbnails = entry.get("thumbnails")
                    if isinstance(thumbnails, list):
                        for thumb in reversed(thumbnails):
                            if isinstance(thumb, dict) and thumb.get("url"):
                                thumbnail = _safe_str(thumb.get("url")).strip()
                                break
                size = _safe_int(entry.get("filesize"))
                if size is None:
                    size = _safe_int(entry.get("filesize_approx"))
                if size is not None and size <= 0:
                    size = None
                raw_index = _safe_int(entry.get("playlist_index"))
                index = raw_index if raw_index is not None and raw_index > 0 else position
                uploader = _safe_str(
                    entry.get("uploader") or entry.get("channel") or entry.get("creator")
                ).strip()
                entry_tracks = parse_subtitle_tracks(
                    entry.get("subtitles"), entry.get("automatic_captions")
                )
                entry_formats = subtitle_formats_from_raw(
                    entry.get("subtitles"), entry.get("automatic_captions")
                )
                entries.append(
                    MetadataEntry(
                        index=index,
                        media_id=media_id,
                        title=title,
                        url=entry_url,
                        duration=_safe_float(entry.get("duration")),
                        uploader=uploader,
                        thumbnail_url=thumbnail,
                        channel=_safe_str(entry.get("channel")).strip(),
                        availability=availability,
                        is_unavailable=is_unavailable,
                        unavailable_reason=reason,
                        estimated_size=size,
                        subtitle_tracks=entry_tracks,
                        subtitle_formats=entry_formats,
                    )
                )
        formats_raw = data.get("formats")
        formats = tuple(
            _parse_format(item) for item in formats_raw if isinstance(item, dict)
        ) if isinstance(formats_raw, list) else ()

        thumbnail = _safe_str(data.get("thumbnail"))
        if not thumbnail:
            thumbnails = data.get("thumbnails")
            if isinstance(thumbnails, list):
                for thumb in reversed(thumbnails):
                    if isinstance(thumb, dict) and thumb.get("url"):
                        thumbnail = _safe_str(thumb.get("url"))
                        break

        subtitles = data.get("subtitles")
        automatic = data.get("automatic_captions")
        subtitle_tracks = parse_subtitle_tracks(subtitles, automatic)
        subtitle_formats = subtitle_formats_from_raw(subtitles, automatic)
        subtitle_languages = tuple(
            track.language for track in subtitle_tracks if track.is_manual
        )
        automatic_languages = tuple(
            track.language for track in subtitle_tracks if track.is_automatic
        )
        extractor = _safe_str(data.get("extractor"))
        extractor_key = _safe_str(data.get("extractor_key") or data.get("ie_key") or extractor)
        uploader = _safe_str(data.get("uploader") or data.get("channel") or data.get("creator"))
        channel = _safe_str(data.get("channel") or data.get("uploader"))
        title = _safe_str(data.get("title") or data.get("fulltitle"), "Untitled")
        if not title and entries:
            title = f"Playlist ({len(entries)} items)"
        webpage_url = _safe_str(data.get("webpage_url") or data.get("original_url") or request_url)
        reported_count = _safe_int(data.get("playlist_count"))
        count = reported_count
        if is_playlist and count is None:
            count = len(entries) or None
        playlist_mismatch = False
        if is_playlist and reported_count is not None and isinstance(raw_entries, list):
            if reported_count != len(raw_entries):
                playlist_mismatch = True
                issues.append(
                    "yt-dlp reported "
                    f"{reported_count} playlist item{'s' if reported_count != 1 else ''} "
                    f"but returned {len(raw_entries)}. The playlist may be changing, "
                    "private, or only partially available."
                )
        if malformed_entries:
            issues.append(
                f"{malformed_entries} playlist entr{'y was' if malformed_entries == 1 else 'ies were'} "
                "not readable metadata."
            )

        return cls(
            request_url=request_url,
            webpage_url=webpage_url,
            media_id=_safe_str(data.get("id")),
            title=title,
            extractor=extractor,
            extractor_key=extractor_key,
            uploader=uploader,
            channel=channel,
            duration=_safe_float(data.get("duration")),
            thumbnail_url=thumbnail,
            description=_safe_str(data.get("description")),
            upload_date=_format_date(data.get("upload_date")),
            view_count=_safe_int(data.get("view_count")),
            like_count=_safe_int(data.get("like_count")),
            is_playlist=is_playlist,
            playlist_count=count,
            formats=formats,
            subtitle_languages=subtitle_languages,
            automatic_caption_languages=automatic_languages,
            entries=tuple(entries),
            live_status=_safe_str(data.get("live_status")),
            age_limit=_safe_int(data.get("age_limit")),
            availability=_safe_str(data.get("availability")),
            webpage_domain=_safe_str(data.get("webpage_url_domain")),
            subtitle_tracks=subtitle_tracks,
            subtitle_formats=subtitle_formats,
            playlist_count_reported=reported_count,
            playlist_mismatch=playlist_mismatch,
            metadata_issues=tuple(issues),
            raw=dict(data),
        )


class MetadataExtractor(QObject):
    """Runs metadata inspections concurrently and reports results by request id."""

    started = Signal(str, str)                 # request_id, url
    finished = Signal(str, object)             # request_id, MediaMetadata
    failed = Signal(str, object)               # request_id, ErrorInfo

    def __init__(self, process_manager: ProcessManager, ytdlp: YtDlpManager, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pm = process_manager
        self._ytdlp = ytdlp
        self._requests: dict[str, str] = {}     # request_id -> process key
        self._cancelled: set[str] = set()
        self._cache: dict[str, tuple[float, MediaMetadata]] = {}

    def clear_cache(self) -> None:
        self._cache.clear()

    def cached_for(self, url: str) -> MediaMetadata | None:
        """Return a fresh cached inspection for ``url`` if one exists."""

        entry = self._cache.get(url.strip())
        if entry is None:
            return None
        saved_at, metadata = entry
        if time.monotonic() - saved_at > _METADATA_CACHE_TTL_SECONDS:
            self._cache.pop(url.strip(), None)
            return None
        return metadata

    def _remember(self, url: str, metadata: MediaMetadata) -> None:
        key = url.strip()
        self._cache.pop(key, None)
        self._cache[key] = (time.monotonic(), metadata)
        while len(self._cache) > _METADATA_CACHE_MAX_ENTRIES:
            oldest = next(iter(self._cache))
            self._cache.pop(oldest, None)

    def extract(
        self,
        url: str,
        context: BuildContext,
        *,
        timeout_ms: int = 120_000,
        force_refresh: bool = False,
    ) -> str | None:
        """Start metadata inspection. Returns a request id, or emits failed."""

        request_id = uuid.uuid4().hex
        normalized_url = url.strip()
        if not force_refresh:
            cached = self.cached_for(normalized_url)
            if cached is not None:
                # Replay a cached inspection asynchronously so callers can set
                # their request id before signals arrive, matching process flow.
                def emit_cached() -> None:
                    if request_id in self._cancelled:
                        self._cancelled.discard(request_id)
                        return
                    self.started.emit(request_id, normalized_url)
                    self.finished.emit(request_id, cached)

                QTimer.singleShot(0, emit_cached)
                return request_id
        try:
            program = self._ytdlp.program()
        except (YtdlStudioError, OSError, RuntimeError, ValueError, TypeError) as exc:
            self.failed.emit(request_id, classify_error(str(exc)))
            return None
        key = f"metadata:{request_id}"
        args = build_metadata_args(url, context, program=program)
        stdout_lines: list[str] = []
        stderr_lines: list[str] = []
        state = {"chars": 0, "aborted": False}
        try:
            proc = self._pm.start(key, program, args, timeout_ms=timeout_ms)
        except (YtdlStudioError, OSError, RuntimeError, ValueError, TypeError) as exc:
            error = ErrorInfo(
                code="engine_start_failed", title="Could not start yt-dlp",
                message="Metadata inspection could not start.",
                hint="Check the yt-dlp executable in Settings → Dependencies.", retryable=False,
                detail=redact_text(str(exc)),
            )
            logger.warning("Metadata process failed to start: %s", exc)
            self.failed.emit(request_id, error)
            return None
        self._requests[request_id] = key
        logger.info("Metadata inspection started", extra={"event": "metadata.start", "task_id": request_id, "url": url})
        self.started.emit(request_id, url)

        def on_line(stream: str, line: str) -> None:
            if state["aborted"]:
                return
            state["chars"] += len(line) + 1
            if stream == "stdout":
                stdout_lines.append(line)
            else:
                stderr_lines.append(line)
            if state["chars"] > _MAX_METADATA_BYTES:
                state["aborted"] = True
                self._pm.terminate(key, grace_ms=1000)

        def on_finished(code: int, status: str) -> None:
            self._requests.pop(request_id, None)
            if request_id in self._cancelled:
                self._cancelled.discard(request_id)
                return
            timed_out = bool(proc.timed_out)
            if state["aborted"]:
                self.failed.emit(
                    request_id,
                    ErrorInfo(
                        code="metadata_too_large", title="Metadata response too large",
                        message="yt-dlp returned more metadata than the application can safely inspect.",
                        hint="Try a more specific URL, or use CLI Console with custom arguments.", retryable=False,
                        detail="Response exceeded the 64 MiB safety limit.",
                    ),
                )
                return
            stdout_text = "\n".join(stdout_lines)
            stderr_text = "\n".join(stderr_lines)
            if code != 0 or timed_out:
                error = classify_error(
                    extract_error_line(stderr_lines) or stderr_text or stdout_text,
                    exit_code=code, timed_out=timed_out,
                )
                logger.warning("Metadata inspection failed: %s", error.code, extra={"task_id": request_id, "exit_code": code})
                self.failed.emit(request_id, error)
                return
            try:
                data = _load_json_output(stdout_text)
                metadata = MediaMetadata.from_ytdlp(data, url)
                self._remember(normalized_url, metadata)
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                logger.warning("Metadata JSON parse failed: %s", exc, extra={"task_id": request_id})
                detail = (stderr_text or stdout_text)[-1500:]
                self.failed.emit(
                    request_id,
                    ErrorInfo(
                        code="metadata_parse", title="Could not read metadata",
                        message="yt-dlp finished but its JSON output could not be parsed.",
                        hint="Update yt-dlp or try the URL in CLI Console with --dump-single-json.",
                        retryable=False, detail=redact_text(detail),
                    ),
                )
                return
            logger.info("Metadata inspection finished", extra={"event": "metadata.finished", "task_id": request_id})
            self.finished.emit(request_id, metadata)

        proc.line.connect(on_line)
        proc.finished.connect(on_finished)
        return request_id

    def cancel(self, request_id: str) -> None:
        self._cancelled.add(request_id)
        key = self._requests.pop(request_id, None)
        if key:
            self._pm.terminate(key, grace_ms=1000)

    def cancel_all(self) -> None:
        for request_id in list(self._requests):
            self.cancel(request_id)


def _load_json_output(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("yt-dlp produced no metadata output.")
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise
        data = json.loads(cleaned[start : end + 1])
    if not isinstance(data, dict):
        raise TypeError("Expected a JSON object from yt-dlp.")
    return data
