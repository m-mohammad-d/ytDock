"""Machine-readable yt-dlp progress parsing.

Downloads are started with explicit ``--progress-template`` and ``--print``
templates (see :mod:`ytdl_studio.engine.argument_builder`). The parser reads
those structured lines and never depends on animated terminal progress bars.
Human-readable lines are still classified so the UI can show post-processing
stages, warnings, and errors.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ytdl_studio.downloads.models import DownloadProgress

PROGRESS_PREFIX = "__YTDL_PROGRESS__"
ITEM_PREFIX = "__YTDL_ITEM__"
FILE_PREFIX = "__YTDL_FILE__"

# Fields are tab-separated; download progress output is intentionally free of
# user-controlled text so a title containing tabs/newlines cannot corrupt it.
PROGRESS_TEMPLATE = (
    "download:" + PROGRESS_PREFIX
    + "\t%(progress.status)s"
    + "\t%(progress.downloaded_bytes)s"
    + "\t%(progress.total_bytes)s"
    + "\t%(progress.total_bytes_estimate)s"
    + "\t%(progress.speed)s"
    + "\t%(progress.eta)s"
    + "\t%(progress.fragment_index)s"
    + "\t%(progress.fragment_count)s"
)
ITEM_TEMPLATE = "before_dl:" + ITEM_PREFIX + "\t%(playlist_index)s\t%(playlist_count)s\t%(title)s"
FILE_TEMPLATE = "after_move:" + FILE_PREFIX + "\t%(filepath)s"

_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_POSTPROCESSOR_RE = re.compile(r"^\[([A-Za-z0-9_]+)\]\s*(.*)$")
_POSTPROCESSORS = frozenset({
    "Merger", "ExtractAudio", "VideoRemuxer", "VideoConvertor", "Metadata", "EmbedThumbnail",
    "EmbedSubtitle", "SubtitlesConvertor", "ThumbnailsConvertor", "SponsorBlock", "ModifyChapters",
    "SplitChapters", "FixupM4a", "FixupM3u8", "FixupStretched", "FixupTimestamp", "FixupDuration",
    "MoveFiles", "AtomicParsley", "FFmpegPostProcessor", "XAttrMetadata", "Exec",
})
_ERROR_HINTS = ("ERROR:", "Error:")

_NULL_VALUES = {"", "na", "n/a", "none", "null", "nan", "--"}


@dataclass(frozen=True)
class ProgressUpdate:
    """A classified output line. ``kind`` determines which fields are set."""

    kind: str  # progress | item | file | postprocess | error | warning | info
    raw: str
    progress: DownloadProgress | None = None
    item_index: int | None = None
    item_count: int | None = None
    title: str | None = None
    filepath: str | None = None
    postprocessor: str | None = None
    message: str | None = None
    status: str | None = None  # raw yt-dlp progress status


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text).replace("\r", "")


def _is_null(value: str) -> bool:
    return value.strip().lower() in _NULL_VALUES


def _optional_int(value: str) -> int | None:
    if _is_null(value):
        return None
    try:
        return int(float(value.strip()))
    except ValueError:
        return None


def _optional_float(value: str) -> float | None:
    if _is_null(value):
        return None
    try:
        result = float(value.strip())
    except ValueError:
        return None
    if result != result:  # NaN
        return None
    return result


def parse_progress_fields(values: list[str]) -> tuple[DownloadProgress | None, str | None, bool]:
    """Parse the eight template fields.

    Returns ``(progress, status, well_formed)``. Malformed lines return
    ``(None, None, False)`` instead of raising.
    """

    if len(values) < 8:
        return None, None, False
    status = values[0].strip()
    downloaded = _optional_int(values[1])
    total = _optional_int(values[2])
    estimate = _optional_int(values[3])
    speed = _optional_float(values[4])
    eta = _optional_int(values[5])
    fragment_index = _optional_int(values[6])
    fragment_count = _optional_int(values[7])
    effective_total = total if total and total > 0 else (estimate if estimate and estimate > 0 else None)
    percent: float | None = None
    if status == "finished":
        percent = 100.0
    elif downloaded is not None and effective_total:
        percent = max(0.0, min(100.0, downloaded / effective_total * 100.0))
    elif fragment_index and fragment_count and fragment_count > 0:
        percent = max(0.0, min(100.0, fragment_index / fragment_count * 100.0))
    if status == "error":
        percent = None
    progress = DownloadProgress(
        percent=percent,
        downloaded_bytes=downloaded,
        total_bytes=effective_total,
        speed=speed,
        eta=eta,
        fragment_index=fragment_index,
        fragment_count=fragment_count,
        status_text=status,
    )
    return progress, status, True


class ProgressParser:
    """Stateful parser for a single task's stdout/stderr stream."""

    def __init__(self) -> None:
        self.current_item: int | None = None
        self.item_count: int | None = None
        self.last_progress: DownloadProgress | None = None

    def feed(self, line: str) -> ProgressUpdate | None:
        cleaned = strip_ansi(line).rstrip("\r\n")
        if not cleaned:
            return None
        # Remove stray carriage-return redraws, keeping the final segment.
        if "\r" in cleaned:
            cleaned = cleaned.split("\r")[-1]
        if cleaned.startswith(PROGRESS_PREFIX):
            return self._parse_progress(cleaned)
        if cleaned.startswith(ITEM_PREFIX):
            return self._parse_item(cleaned)
        if cleaned.startswith(FILE_PREFIX):
            return self._parse_file(cleaned)
        if cleaned.startswith(_ERROR_HINTS):
            return ProgressUpdate(kind="error", message=cleaned, raw=cleaned)
        if cleaned.startswith("WARNING:"):
            return ProgressUpdate(kind="warning", message=cleaned, raw=cleaned)
        match = _POSTPROCESSOR_RE.match(cleaned)
        if match and match.group(1) in _POSTPROCESSORS:
            name, rest = match.group(1), match.group(2).strip()
            if rest:
                return ProgressUpdate(
                    kind="postprocess", postprocessor=name, message=cleaned, raw=cleaned
                )
        return ProgressUpdate(kind="info", message=cleaned, raw=cleaned)

    def _parse_progress(self, line: str) -> ProgressUpdate:
        body = line[len(PROGRESS_PREFIX):]
        if body.startswith("\t"):
            body = body[1:]
        values = body.split("\t")
        progress, status, ok = parse_progress_fields(values)
        if not ok or progress is None:
            return ProgressUpdate(kind="info", message=line, raw=line)
        self.last_progress = progress
        return ProgressUpdate(
            kind="progress", raw=line, progress=progress, status=status,
            message=progress.status_text,
        )

    def _parse_item(self, line: str) -> ProgressUpdate:
        body = line[len(ITEM_PREFIX):]
        if body.startswith("\t"):
            body = body[1:]
        parts = body.split("\t", 2)
        index = _optional_int(parts[0]) if len(parts) > 0 else None
        count = _optional_int(parts[1]) if len(parts) > 1 else None
        title = parts[2].strip() if len(parts) > 2 and parts[2].strip() else None
        if index is not None:
            self.current_item = index
        if count is not None:
            self.item_count = count
        return ProgressUpdate(
            kind="item", raw=line, item_index=index, item_count=count, title=title
        )

    def _parse_file(self, line: str) -> ProgressUpdate:
        body = line[len(FILE_PREFIX):]
        if body.startswith("\t"):
            body = body[1:]
        filepath = body.strip()
        if not filepath:
            return ProgressUpdate(kind="info", raw=line, message=line)
        return ProgressUpdate(kind="file", raw=line, filepath=filepath)


def overall_progress(
    percent: float | None,
    *,
    item_index: int | None = None,
    item_count: int | None = None,
    item_finished: bool = False,
) -> float | None:
    """Combine the current item's percentage with playlist position."""

    if not item_count or item_count <= 1 or not item_index or item_index < 1:
        if item_finished:
            return 100.0 if percent is None else percent
        return percent
    index = max(1, min(item_index, item_count))
    if item_finished:
        return min(100.0, index / item_count * 100.0)
    if percent is None:
        return None
    return min(100.0, ((index - 1) + max(0.0, min(100.0, percent)) / 100.0) / item_count * 100.0)
