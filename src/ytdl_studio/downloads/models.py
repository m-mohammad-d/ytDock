"""Immutable download domain objects shared by services, storage, and UI."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from enum import Enum
from typing import Any


class DownloadStatus(str, Enum):
    PENDING = "pending"
    EXTRACTING = "extracting"
    DOWNLOADING = "downloading"
    PROCESSING = "processing"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_active(self) -> bool:
        return self in {
            DownloadStatus.EXTRACTING,
            DownloadStatus.DOWNLOADING,
            DownloadStatus.PROCESSING,
        }

    @property
    def is_terminal(self) -> bool:
        return self in {DownloadStatus.COMPLETED, DownloadStatus.FAILED, DownloadStatus.CANCELLED}

    @property
    def is_running_like(self) -> bool:
        """Active or paused: occupies a download slot and owns a process."""

        return self.is_active or self is DownloadStatus.PAUSED

    @property
    def label(self) -> str:
        return {
            DownloadStatus.PENDING: "Queued",
            DownloadStatus.EXTRACTING: "Extracting",
            DownloadStatus.DOWNLOADING: "Downloading",
            DownloadStatus.PROCESSING: "Processing",
            DownloadStatus.PAUSED: "Paused",
            DownloadStatus.COMPLETED: "Completed",
            DownloadStatus.FAILED: "Failed",
            DownloadStatus.CANCELLED: "Cancelled",
        }[self]


@dataclass(frozen=True)
class SubtitleOptions:
    write_subs: bool = False
    write_auto_subs: bool = False
    languages: str = "en"
    all_languages: bool = False
    embed: bool = False
    sub_format: str = ""
    convert_format: str = ""
    # ``mode`` is "manual", "auto", or "both" for newly saved records; empty
    # keeps legacy flag-derived semantics for old records.
    mode: str = ""
    # When true the media stream is skipped and only subtitles are written.
    skip_download: bool = False

    @property
    def subs_only(self) -> bool:
        return self.skip_download

    def effective_mode(self) -> str:
        mode = (self.mode or "").strip().lower()
        if mode in {"manual", "auto", "both"}:
            return mode
        if self.write_subs and self.write_auto_subs:
            return "both"
        if self.write_auto_subs:
            return "auto"
        return "manual"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> SubtitleOptions:
        data = data or {}
        write_subs = bool(data.get("write_subs", False))
        write_auto_subs = bool(data.get("write_auto_subs", False))
        mode = str(data.get("mode", "") or "")
        if not mode:
            if write_subs and write_auto_subs:
                mode = "both"
            elif write_auto_subs:
                mode = "auto"
            elif write_subs:
                mode = "manual"
        return cls(
            write_subs=write_subs,
            write_auto_subs=write_auto_subs,
            languages=str(data.get("languages", "en")),
            all_languages=bool(data.get("all_languages", False)),
            embed=bool(data.get("embed", False)),
            sub_format=str(data.get("sub_format", "")),
            convert_format=str(data.get("convert_format", "")),
            mode=mode,
            skip_download=bool(data.get("skip_download", data.get("subs_only", False))),
        )


@dataclass(frozen=True)
class PlaylistOptions:
    items: str = ""
    start: int | None = None
    end: int | None = None
    reverse: bool = False
    random: bool = False
    max_downloads: int | None = None
    match_filter: str = ""
    break_on_existing: bool = False
    ignore_errors: bool = False
    download_archive: str = ""
    # Structured selection mirrored from the UI checkbox table. ``items`` is
    # still the canonical yt-dlp selector; this keeps programmatic API users
    # able to pass explicit indices without formatting strings.
    selected_items: tuple[int, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["selected_items"] = list(self.selected_items)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> PlaylistOptions:
        data = data or {}

        def optional_int(key: str) -> int | None:
            value = data.get(key)
            if value in (None, ""):
                return None
            return int(value)

        raw_selected = data.get("selected_items", ())
        selected: list[int] = []
        if isinstance(raw_selected, str):
            raw_selected = [part for part in raw_selected.split(",") if part.strip()]
        if isinstance(raw_selected, (list, tuple)):
            for item in raw_selected:
                try:
                    value = int(item)
                except (TypeError, ValueError):
                    continue
                if value > 0 and value not in selected:
                    selected.append(value)

        return cls(
            items=str(data.get("items", "")),
            start=optional_int("start"),
            end=optional_int("end"),
            reverse=bool(data.get("reverse", False)),
            random=bool(data.get("random", False)),
            max_downloads=optional_int("max_downloads"),
            match_filter=str(data.get("match_filter", "")),
            break_on_existing=bool(data.get("break_on_existing", False)),
            ignore_errors=bool(data.get("ignore_errors", False)),
            download_archive=str(data.get("download_archive", "")),
            selected_items=tuple(selected),
        )


@dataclass(frozen=True)
class DownloadOptions:
    """User-selectable settings for one download task.

    ``extra_args`` are opaque user-supplied argument tokens appended verbatim
    after application-managed arguments (unless ``raw_cli`` is set, in which
    case ``extra_args`` is the complete argv and nothing is added).
    """

    output_dir: str = ""
    output_template: str = ""
    format_selector: str = "bv*+ba/b"
    format_sort: str = ""
    merge_output_format: str = ""
    recode_video: str = ""
    remux_video: str = ""
    audio_only: bool = False
    audio_format: str = "mp3"
    audio_quality: str = "0"
    embed_thumbnail: bool = False
    embed_metadata: bool = False
    write_thumbnail: bool = False
    write_description: bool = False
    write_info_json: bool = False
    subtitles: SubtitleOptions = field(default_factory=SubtitleOptions)
    playlist: PlaylistOptions = field(default_factory=PlaylistOptions)
    extra_args: tuple[str, ...] = ()
    raw_cli: bool = False
    # Structured quality choices kept alongside the generated selector so the
    # task record remains self-describing. Existing records without these
    # fields load with defaults and keep their stored format_selector.
    resolution: int | None = None
    frame_rate: int | None = None
    video_codec: str = ""
    audio_codec: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["extra_args"] = list(self.extra_args)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> DownloadOptions:
        data = data or {}
        known = {
            "output_dir", "output_template", "format_selector", "format_sort", "merge_output_format",
            "recode_video", "remux_video", "audio_only", "audio_format", "audio_quality",
            "embed_thumbnail", "embed_metadata", "write_thumbnail",
            "write_description", "write_info_json", "extra_args", "raw_cli",
            "resolution", "frame_rate", "video_codec", "audio_codec",
        }
        values = {key: data[key] for key in known if key in data}
        values["extra_args"] = tuple(str(token) for token in values.get("extra_args", []))
        for key in ("resolution", "frame_rate"):
            if key in values:
                raw = values[key]
                if raw in (None, ""):
                    values[key] = None
                else:
                    try:
                        values[key] = int(raw)
                    except (TypeError, ValueError):
                        values[key] = None
        for key in ("video_codec", "audio_codec"):
            if key in values:
                values[key] = str(values[key] or "")
        values["subtitles"] = SubtitleOptions.from_dict(data.get("subtitles"))
        values["playlist"] = PlaylistOptions.from_dict(data.get("playlist"))
        return cls(**values)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True)

    @classmethod
    def from_json(cls, value: str | None) -> DownloadOptions:
        if not value:
            return cls()
        try:
            return cls.from_dict(json.loads(value))
        except (ValueError, TypeError):
            return cls()


@dataclass(frozen=True)
class DownloadProgress:
    percent: float | None = None       # 0..100; None means indeterminate
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    speed: float | None = None
    eta: int | None = None
    fragment_index: int | None = None
    fragment_count: int | None = None
    status_text: str = ""


@dataclass(frozen=True)
class DownloadItem:
    """Per-item status for a playlist download."""

    index: int
    title: str
    url: str
    video_id: str = ""
    thumbnail_url: str = ""
    uploader: str = ""
    duration: float | None = None
    availability: str = ""
    estimated_size: int | None = None
    unavailable_reason: str = ""
    status: DownloadStatus = DownloadStatus.PENDING
    progress: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: int | None = None
    error: str | None = None
    error_code: str | None = None
    output_paths: tuple[str, ...] = ()

    @property
    def primary_output(self) -> str:
        return self.output_paths[0] if self.output_paths else ""

    @property
    def display_title(self) -> str:
        return self.title or self.url or f"Item {self.index}"

    @property
    def is_unavailable(self) -> bool:
        return bool(self.unavailable_reason)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        data["output_paths"] = list(self.output_paths)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> DownloadItem:
        data = data or {}
        try:
            status = DownloadStatus(str(data.get("status", DownloadStatus.PENDING.value)))
        except ValueError:
            status = DownloadStatus.PENDING
        duration = data.get("duration")
        try:
            duration_value = float(duration) if duration not in (None, "") else None
        except (TypeError, ValueError):
            duration_value = None
        size = data.get("estimated_size")
        try:
            size_value = int(size) if size not in (None, "") else None
        except (TypeError, ValueError):
            size_value = None
        paths_raw = data.get("output_paths") or ()
        if isinstance(paths_raw, str):
            paths_raw = (paths_raw,)
        return cls(
            index=int(data.get("index", 0) or 0),
            title=str(data.get("title", "") or ""),
            url=str(data.get("url", "") or ""),
            video_id=str(data.get("video_id", "") or ""),
            thumbnail_url=str(data.get("thumbnail_url", "") or ""),
            uploader=str(data.get("uploader", "") or ""),
            duration=duration_value,
            availability=str(data.get("availability", "") or ""),
            estimated_size=size_value,
            unavailable_reason=str(data.get("unavailable_reason", "") or ""),
            status=status,
            progress=float(data.get("progress", 0.0) or 0.0),
            downloaded_bytes=int(data.get("downloaded_bytes", 0) or 0),
            total_bytes=(
                int(data["total_bytes"])
                if data.get("total_bytes") not in (None, "")
                else None
            ),
            error=(str(data["error"]) if data.get("error") else None),
            error_code=(str(data["error_code"]) if data.get("error_code") else None),
            output_paths=tuple(str(p) for p in paths_raw if p),
        )

    def with_changes(self, **changes: Any) -> DownloadItem:
        return replace(self, **changes)


@dataclass(frozen=True)
class DownloadTask:
    """A download record. Treat instances as immutable snapshots."""

    id: str
    url: str
    title: str
    status: DownloadStatus
    options: DownloadOptions
    output_dir: str = ""
    extractor: str = ""
    thumbnail_url: str = ""
    progress: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: int | None = None
    speed: float | None = None
    eta: int | None = None
    current_item: int | None = None
    total_items: int | None = None
    error: str | None = None
    error_code: str | None = None
    created_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    queue_position: int = 0
    retry_count: int = 0
    output_paths: tuple[str, ...] = ()
    uploader: str = ""
    duration: float | None = None
    file_type: str = ""
    media_kind: str = "video"     # "video" | "audio"
    items: tuple[DownloadItem, ...] = ()

    @property
    def display_title(self) -> str:
        return self.title.strip() or self.url

    @property
    def primary_output(self) -> str:
        return self.output_paths[0] if self.output_paths else ""

    @property
    def is_playlist(self) -> bool:
        return bool((self.total_items and self.total_items > 1) or len(self.items) > 1)

    @property
    def effective_file_type(self) -> str:
        if self.file_type:
            return self.file_type
        if self.media_kind == "audio":
            return self.options.audio_format or "audio"
        if self.options.merge_output_format:
            return self.options.merge_output_format
        return "media"

    def with_changes(self, **changes: Any) -> DownloadTask:
        return replace(self, **changes)

    def copy(self) -> DownloadTask:
        return replace(self)


@dataclass(frozen=True)
class QueueSummary:
    total: int = 0
    completed: int = 0
    active: int = 0
    failed: int = 0
    pending: int = 0
    paused: int = 0
    cancelled: int = 0
    total_bytes: int = 0
    aggregate_speed: float = 0.0


@dataclass(frozen=True)
class ActivityPoint:
    day: str = ""
    completed: int = 0
    failed: int = 0
    bytes_downloaded: int = 0


@dataclass(frozen=True)
class HistoryFilter:
    search: str = ""
    statuses: tuple[DownloadStatus, ...] = ()
    extractors: tuple[str, ...] = ()
    file_types: tuple[str, ...] = ()
    date_from: datetime | None = None
    date_to: datetime | None = None
    sort_by: str = "created_at"
    descending: bool = True
