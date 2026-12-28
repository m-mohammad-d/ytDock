"""Export download history and library data to portable formats."""

from __future__ import annotations

import csv
import json
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path

from ytdl_studio.core.exceptions import ValidationError
from ytdl_studio.downloads.models import DownloadStatus, DownloadTask
from ytdl_studio.utils.formatting import to_storage_datetime
from ytdl_studio.utils.redaction import redact_text

EXPORT_FORMATS = ("json", "csv", "m3u")
_MEDIA_EXTENSIONS = {
    ".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".mp3", ".m4a", ".flac", ".wav", ".opus", ".aac", ".ogg", ".vorbis",
}


def path_extension(path: str) -> str:
    return Path(path).suffix.lower().lstrip(".") if path else ""


def _primary_media_path(paths: Iterable[str]) -> str:
    candidates = [str(path) for path in paths if path]
    for candidate in candidates:
        if Path(candidate).suffix.lower() in _MEDIA_EXTENSIONS:
            return candidate
    return candidates[0] if candidates else ""


def _iso(value) -> str:
    if value is None:
        return ""
    stored = to_storage_datetime(value)
    return (stored.isoformat() + "Z") if stored else ""


def _task_to_export_dict(task: DownloadTask) -> dict[str, object]:
    """History export deliberately omits raw extra_args and all credentials."""

    return {
        "id": task.id,
        "url": redact_text(task.url),
        "title": task.title,
        "status": task.status.value,
        "extractor": task.extractor,
        "uploader": task.uploader,
        "file_type": task.effective_file_type,
        "media_kind": task.media_kind,
        "downloaded_bytes": task.downloaded_bytes,
        "total_bytes": task.total_bytes,
        "progress": task.progress,
        "created_at": _iso(task.created_at),
        "started_at": _iso(task.started_at),
        "completed_at": _iso(task.completed_at),
        "output_paths": list(task.output_paths),
        "error": redact_text(task.error) if task.error else None,
        "format_selector": task.options.format_selector,
        "audio_only": task.options.audio_only,
        "audio_format": task.options.audio_format,
    }


class ExportService:
    def export_history(self, tasks: Iterable[DownloadTask], path: str | Path, fmt: str | None = None) -> Path:
        target = Path(path).expanduser()
        chosen = (fmt or target.suffix.lstrip(".")).lower()
        if chosen not in EXPORT_FORMATS:
            raise ValidationError(f"Unsupported export format “{chosen}”. Use JSON, CSV, or M3U.")
        task_list = list(tasks)
        if chosen == "json":
            payload = {
                "application": "YTDL Studio",
                "schema": 1,
                "exported_count": len(task_list),
                "downloads": [_task_to_export_dict(task) for task in task_list],
            }
            content = json.dumps(payload, ensure_ascii=False, indent=2)
            _atomic_write_text(target, content)
        elif chosen == "csv":
            _write_csv(target, task_list)
        else:
            _write_m3u(target, task_list)
        return target

    def export_library_m3u(self, tasks: Iterable[DownloadTask], path: str | Path) -> Path:
        expanded: list[DownloadTask] = []
        for task in tasks:
            if not task.items:
                expanded.append(task)
                continue
            item_tasks: list[DownloadTask] = []
            for item in task.items:
                if item.status != DownloadStatus.COMPLETED:
                    continue
                media = _primary_media_path(item.output_paths)
                if not media:
                    continue
                item_tasks.append(task.with_changes(
                    id=f"{task.id}:{item.index}",
                    title=item.display_title,
                    uploader=item.uploader or task.uploader,
                    url=item.url or task.url,
                    output_paths=(media,),
                    items=(),
                ))
            if item_tasks:
                expanded.extend(item_tasks)
            elif task.output_paths:
                expanded.append(task)
        return self.export_history(expanded, path, "m3u")


def _atomic_write_text(target: Path, content: str, *, encoding: str = "utf-8") -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".ytdl-studio-export-", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as handle:
            handle.write(content)
        os.replace(temp_name, target)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _write_csv(target: Path, tasks: list[DownloadTask]) -> None:
    fieldnames = [
        "id", "title", "url", "status", "extractor", "uploader", "file_type", "media_kind",
        "downloaded_bytes", "total_bytes", "progress", "created_at", "started_at", "completed_at",
        "output_paths", "error", "format_selector", "audio_only", "audio_format",
    ]
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".ytdl-studio-export-", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            for task in tasks:
                row = _task_to_export_dict(task)
                row["output_paths"] = os.pathsep.join(task.output_paths)
                for key, value in row.items():
                    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                        row[key] = "'" + value
                writer.writerow(row)
        os.replace(temp_name, target)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _write_m3u(target: Path, tasks: list[DownloadTask]) -> None:
    lines = ["#EXTM3U"]
    for task in tasks:
        output = _primary_media_path(task.output_paths)
        if not output or task.status.value != "completed":
            continue
        extension = path_extension(output)
        if extension and f".{extension}" not in _MEDIA_EXTENSIONS:
            continue
        if "\n" in output or "\r" in output:
            continue
        description = " - ".join(filter(None, (task.uploader, task.title)))
        lines.append("#EXTINF:-1," + " ".join(description.splitlines()))
        lines.append(output)
    _atomic_write_text(target, "\n".join(lines) + "\n")
