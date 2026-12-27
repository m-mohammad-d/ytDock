"""Download orchestration: queue, processes, progress, retries, and persistence.

All methods run in the GUI thread. Blocking work happens only inside yt-dlp
child processes whose output is delivered asynchronously by QProcess.
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer

from ytdl_studio.core.config import DEFAULT_FORMAT, DEFAULT_OUTPUT_TEMPLATE
from ytdl_studio.core.events import EventBus
from ytdl_studio.core.exceptions import (
    InvalidTaskStateError,
    ValidationError,
    YtdlStudioError,
)
from ytdl_studio.database.repositories.downloads import DownloadRepository
from ytdl_studio.downloads.models import (
    DownloadOptions,
    DownloadStatus,
    DownloadTask,
    HistoryFilter,
    QueueSummary,
)
from ytdl_studio.downloads.queue_manager import QueueManager
from ytdl_studio.downloads.scheduler import RetryPolicy
from ytdl_studio.engine.argument_builder import (
    BuildContext,
    BuiltCommand,
    build_command,
)
from ytdl_studio.engine.error_classifier import (
    ErrorInfo,
    classify_error,
    clean_diagnostic,
)
from ytdl_studio.engine.js_runtime import js_runtime_arguments
from ytdl_studio.engine.metadata_extractor import MediaMetadata
from ytdl_studio.engine.process_manager import ManagedProcess, ProcessManager
from ytdl_studio.engine.progress_parser import (
    ProgressParser,
    ProgressUpdate,
    overall_progress,
)
from ytdl_studio.engine.yt_dlp_manager import YtDlpManager
from ytdl_studio.services.cookie_service import CookieService
from ytdl_studio.services.ffmpeg_service import FFmpegService
from ytdl_studio.services.settings_service import SettingsService
from ytdl_studio.utils.formatting import utcnow
from ytdl_studio.utils.redaction import contains_credentials, redact_text
from ytdl_studio.utils.validation import (
    is_valid_url,
    normalize_url,
    parse_argument_string,
    validate_output_dir,
)

logger = logging.getLogger(__name__)

_PROGRESS_PERSIST_INTERVAL = 1.0
_STATS_THROTTLE_MS = 500
_MAX_LOGGED_TASKS = 150
_MAX_LOG_LINES_PER_TASK = 250


@dataclass
class _Runtime:
    task_id: str
    program: str
    args: list[str]
    preview: str
    process: ManagedProcess | None = None
    parser: ProgressParser = field(default_factory=ProgressParser)
    stdout_tail: deque[str] = field(default_factory=lambda: deque(maxlen=80))
    stderr_tail: deque[str] = field(default_factory=lambda: deque(maxlen=120))
    error_lines: list[str] = field(default_factory=list)
    cancel_requested: bool = False
    previous_status: DownloadStatus | None = None
    last_persist: float = 0.0
    item_index: int | None = None
    item_count: int | None = None
    completed_item_bytes: int = 0
    current_item_downloaded: int = 0
    output_paths: list[str] = field(default_factory=list)


class DownloadManager(QObject):
    """Single source of truth for downloads, queue ordering, and history."""

    def __init__(
        self,
        repository: DownloadRepository,
        process_manager: ProcessManager,
        ytdlp: YtDlpManager,
        metadata_extractor: Any,
        settings: SettingsService,
        ffmpeg: FFmpegService,
        cookies: CookieService,
        events: EventBus,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._repo = repository
        self._pm = process_manager
        self._ytdlp = ytdlp
        self._metadata_extractor = metadata_extractor
        self._settings = settings
        self._ffmpeg = ffmpeg
        self._cookies = cookies
        self._bus = events
        self._tasks: dict[str, DownloadTask] = {}
        self._queue = QueueManager()
        self._runtimes: dict[str, _Runtime] = {}
        self._deferred: dict[str, float] = {}
        self._task_logs: OrderedDict[str, deque[str]] = OrderedDict()
        self._started = False
        self._dispatching = False
        self._shutting_down = False
        self._stats_timer_active = False
        self._load_state()

    # ------------------------------------------------------------------ loading
    def _load_state(self) -> None:
        records = self._repo.list_all()
        self._tasks = {task.id: task for task in records}
        pending = sorted(
            (task for task in records if task.status == DownloadStatus.PENDING),
            key=lambda t: (t.queue_position, t.created_at or datetime.min.replace(tzinfo=UTC)),
        )
        recovered: list[DownloadTask] = []
        for task in records:
            if task.status.is_active or task.status == DownloadStatus.PAUSED:
                reset = task.with_changes(
                    status=DownloadStatus.PENDING,
                    progress=0.0,
                    downloaded_bytes=0,
                    total_bytes=None,
                    speed=None,
                    eta=None,
                    current_item=None,
                    error=None,
                    error_code=None,
                    started_at=None,
                    completed_at=None,
                    output_paths=(),
                )
                self._tasks[task.id] = reset
                recovered.append(reset)
        recovered.sort(key=lambda t: t.started_at or t.created_at or datetime.min.replace(tzinfo=UTC))
        recovered_ids = [t.id for t in recovered]
        pending_ids = [t.id for t in pending if t.id not in set(recovered_ids)]
        self._queue.load([*recovered_ids, *pending_ids])
        if recovered:
            # Persist the reset state immediately so a second crash before the
            # dispatch loop still sees these tasks as queued, not active.
            self._repo.update_many(recovered)
        if self._queue.ids():
            self._sync_queue_positions(emit=False)

    def start(self) -> None:
        """Begin dispatching recovered/pending downloads."""

        if self._started or self._shutting_down:
            return
        self._started = True
        self._dispatch()

    # ------------------------------------------------------------------- context
    def _build_context(self) -> BuildContext:
        try:
            extra_tokens = tuple(parse_argument_string(self._settings.get_str("advanced.extra_args")))
        except ValidationError as exc:
            raise ValidationError(f"Global extra arguments: {exc.message}") from exc
        advanced = self._settings.get_advanced_values()
        ffmpeg_path = self._ffmpeg.info.program if self._ffmpeg.info.available else ""
        progress_delta = ""
        auto_js_runtimes: tuple[str, ...] = ()
        catalog = self._ytdlp.help_catalog
        if catalog.loaded and catalog.option_for_flag("--progress-delta") is not None:
            progress_delta = "0.5"
        if (
            catalog.loaded
            and catalog.option_for_flag("--js-runtimes") is not None
            and not advanced.get("js_runtimes")
        ):
            # Recent yt-dlp versions only enable Deno by default; pass any
            # detected runtime (usually Node.js) so YouTube formats resolve.
            auto_js_runtimes = js_runtime_arguments()
        return BuildContext(
            default_output_dir=self._settings.get_str("download.directory"),
            default_output_template=self._settings.get_str("download.output_template") or DEFAULT_OUTPUT_TEMPLATE,
            default_format=self._settings.get_str("download.default_format") or DEFAULT_FORMAT,
            temp_directory=self._settings.get_str("download.temp_directory").strip(),
            ffmpeg_path=ffmpeg_path,
            ignore_config=self._settings.get_bool("engine.ignore_config", True),
            advanced_values=advanced,
            global_extra_args=extra_tokens,
            progress_delta=progress_delta,
            auto_js_runtimes=auto_js_runtimes,
        )

    def build_context(self) -> BuildContext:
        """Public snapshot of current settings used for metadata and previews."""

        return self._build_context()

    def preview_command(self, url: str, options: DownloadOptions) -> BuiltCommand:
        """Build a redacted command preview without creating files or starting yt-dlp."""

        context = self._build_context()
        program = self._ytdlp.info.program if self._ytdlp.info.available else "yt-dlp"
        return build_command(url, self._with_preview_output_dir(options), context, program=program)

    def _with_preview_output_dir(self, options: DownloadOptions) -> DownloadOptions:
        if options.output_dir.strip():
            return options
        base = self._settings.get_str("download.directory")
        try:
            resolved = str(Path(base).expanduser().resolve())
        except OSError:
            resolved = base
        return replace(options, output_dir=resolved)

    # ------------------------------------------------------------------- queries
    def get_task(self, task_id: str) -> DownloadTask | None:
        return self._tasks.get(task_id)

    def all_tasks(self) -> list[DownloadTask]:
        return sorted(
            self._tasks.values(),
            key=lambda t: t.created_at or datetime.min.replace(tzinfo=UTC),
            reverse=True,
        )

    def pending_tasks(self) -> list[DownloadTask]:
        return [self._tasks[tid] for tid in self._queue.ids() if tid in self._tasks]

    def active_tasks(self, *, include_paused: bool = True) -> list[DownloadTask]:
        tasks: list[DownloadTask] = []
        for task_id, runtime in self._runtimes.items():
            if runtime.cancel_requested or runtime.process is None:
                continue
            task = self._tasks.get(task_id)
            if task is None:
                continue
            if task.status.is_active or (include_paused and task.status == DownloadStatus.PAUSED):
                tasks.append(task)
        tasks.sort(key=lambda t: t.started_at or t.created_at or datetime.min.replace(tzinfo=UTC))
        return tasks

    def history(self, filters: HistoryFilter | None = None) -> list[DownloadTask]:
        return self._repo.list_history(filters)

    def library(self) -> list[DownloadTask]:
        return [task for task in self._repo.list_library() if any(Path(p).is_file() for p in task.output_paths)]

    def aggregate_speed(self) -> float:
        total = 0.0
        for task in self.active_tasks(include_paused=False):
            if task.status in {DownloadStatus.DOWNLOADING, DownloadStatus.EXTRACTING} and task.speed:
                total += max(0.0, task.speed)
        return total

    def stats(self) -> QueueSummary:
        summary = self._repo.stats()
        return replace(summary, aggregate_speed=self.aggregate_speed())

    def max_concurrent(self) -> int:
        return max(1, min(10, self._settings.get_int("download.max_concurrent", 3)))

    def is_duplicate(self, url: str) -> DownloadTask | None:
        return self._repo.find_duplicate(url)

    def active_task_for_url(self, url: str) -> DownloadTask | None:
        return self._repo.find_duplicate(url)

    def logs_for(self, task_id: str) -> list[str]:
        """In-memory human-readable log lines for this session (bounded)."""

        lines = self._task_logs.get(task_id)
        return list(lines) if lines is not None else []

    def _remember_log(self, task_id: str, line: str) -> None:
        lines = self._task_logs.get(task_id)
        if lines is None:
            lines = deque(maxlen=_MAX_LOG_LINES_PER_TASK)
            self._task_logs[task_id] = lines
            while len(self._task_logs) > _MAX_LOGGED_TASKS:
                self._task_logs.popitem(last=False)
        lines.append(line)

    # ------------------------------------------------------------------- enqueue
    def enqueue(
        self,
        urls: Sequence[str],
        options: DownloadOptions,
        *,
        priority: bool = False,
        metadata: Mapping[str, MediaMetadata] | None = None,
        seeds: Mapping[str, DownloadTask] | None = None,
    ) -> list[DownloadTask]:
        """Validate, deduplicate, persist, and queue one task per URL."""

        if self._shutting_down:
            raise InvalidTaskStateError("The application is shutting down.")
        raw_urls = [u.strip() for u in urls if u and u.strip()]
        if not raw_urls:
            raise ValidationError("Enter at least one URL to download.")
        metadata = metadata or {}
        seeds = seeds or {}
        if contains_credentials((*raw_urls, *options.extra_args)):
            raise ValidationError("Remove credentials from links and arguments. Use session authentication in Advanced Options.")
        resolved_dir = self._prepare_output_dir(options)
        normalized_options = replace(
            options,
            output_dir=str(resolved_dir),
            extra_args=tuple(str(token) for token in options.extra_args),
        )
        created: list[DownloadTask] = []
        skipped_duplicates: list[str] = []
        invalid: list[str] = []
        seen_in_batch: set[str] = set()
        now = utcnow()
        for url in raw_urls:
            if not is_valid_url(url):
                invalid.append(url)
                continue
            key = normalize_url(url)
            if key in seen_in_batch:
                skipped_duplicates.append(url)
                continue
            seen_in_batch.add(key)
            duplicate = self._repo.find_duplicate(url)
            if duplicate is not None:
                skipped_duplicates.append(url)
                continue
            task = self._new_task(url, normalized_options, now, metadata.get(url), seeds.get(url))
            self._repo.add(task)
            self._tasks[task.id] = task
            created.append(task)
            self._bus.download_added.emit(task)
        if invalid:
            self._bus.notification.emit(
                "warning", "Invalid link skipped",
                f"{len(invalid)} entr{'y was' if len(invalid) == 1 else 'ies were'} not a valid URL: {invalid[0][:80]}",
            )
        if skipped_duplicates:
            self._bus.notification.emit(
                "warning", "Duplicate skipped",
                f"{len(skipped_duplicates)} URL{' is' if len(skipped_duplicates) == 1 else 's are'} already queued or downloading.",
            )
        if not created:
            if not invalid and not skipped_duplicates:
                raise ValidationError("No valid URLs were provided.")
            return []
        self._queue.enqueue_many([task.id for task in created], front=priority)
        self._sync_queue_positions(emit=True)
        self._emit_stats_now()
        self._dispatch()
        return created

    def _prepare_output_dir(self, options: DownloadOptions) -> Path:
        base = options.output_dir.strip() or self._settings.get_str("download.directory")
        try:
            resolved = validate_output_dir(base)
        except ValidationError as exc:
            raise ValidationError(f"Output directory: {exc.message}") from exc
        try:
            resolved.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ValidationError(f"Could not create output directory “{resolved}”: {exc}") from exc
        if not resolved.is_dir():
            raise ValidationError(f"The output path is not a directory: {resolved}")
        if not os.access(resolved, os.W_OK | os.X_OK):
            raise ValidationError(f"The output directory is not writable: {resolved}")
        return resolved

    def _new_task(
        self,
        url: str,
        options: DownloadOptions,
        now: datetime,
        metadata: MediaMetadata | None,
        seed: DownloadTask | None,
    ) -> DownloadTask:
        title = url
        extractor = ""
        uploader = ""
        thumbnail = ""
        duration: float | None = None
        total_items: int | None = 1
        file_type = ""
        if seed is not None:
            title = seed.title or url
            extractor = seed.extractor
            uploader = seed.uploader
            thumbnail = seed.thumbnail_url
            duration = seed.duration
            total_items = seed.total_items or 1
            file_type = seed.file_type
        if metadata is not None:
            title = metadata.title or url
            extractor = metadata.extractor_key or metadata.extractor
            uploader = metadata.uploader or metadata.channel
            thumbnail = metadata.thumbnail_url
            duration = metadata.duration
            total_items = (metadata.playlist_count or len(metadata.entries) or None) if metadata.is_playlist else 1
            file_type = ""
        if options.audio_only:
            file_type = options.audio_format if options.audio_format not in ("", "best") else "audio"
        elif options.merge_output_format:
            file_type = options.merge_output_format
        elif not file_type and options.format_selector:
            lowered = options.format_selector.lower()
            if "audio" in lowered and "video" not in lowered and "+" not in lowered:
                file_type = "audio"
        return DownloadTask(
            id=str(uuid.uuid4()),
            url=url,
            title=title,
            status=DownloadStatus.PENDING,
            options=options,
            output_dir=str(options.output_dir),
            extractor=extractor,
            thumbnail_url=thumbnail,
            created_at=now,
            queue_position=0,
            total_items=total_items,
            uploader=uploader,
            duration=duration,
            file_type=file_type,
            media_kind="audio" if options.audio_only else "video",
        )

    # ------------------------------------------------------------------ dispatch
    def _dispatch(self) -> None:
        if self._started is False or self._shutting_down:
            return
        if self._dispatching:
            return
        self._dispatching = True
        changed = False
        try:
            while self._active_slot_count() < self.max_concurrent():
                candidate = self._queue.next_ready(set(self._deferred.keys()))
                if candidate is None:
                    break
                self._queue.remove(candidate)
                changed = True
                self._sync_queue_positions(emit=False)
                self._start_task(candidate)
            if changed:
                self._sync_queue_positions(emit=False)
        finally:
            self._dispatching = False
        if changed:
            self._bus.queue_changed.emit()

    def _active_slot_count(self) -> int:
        return sum(
            1
            for runtime in self._runtimes.values()
            if runtime.process is not None and not runtime.cancel_requested
        )

    def _start_task(self, task_id: str) -> None:
        task = self._tasks.get(task_id)
        if task is None or task.status != DownloadStatus.PENDING or self._shutting_down:
            return
        self._deferred.pop(task_id, None)
        try:
            context = self._build_context()
            program = self._ytdlp.program()
            self._cookies.validate_or_raise(dict(context.advanced_values))
            self._preflight(task.options, dict(context.advanced_values))
            output_dir = Path(task.options.output_dir or context.default_output_dir)
            output_dir.mkdir(parents=True, exist_ok=True)
            if not os.access(output_dir, os.W_OK | os.X_OK):
                raise ValidationError(f"The output directory is not writable: {output_dir}")
            command = build_command(task.url, task.options, context, program=program)
            argv = command.args
        except YtdlStudioError as exc:
            info = ErrorInfo(
                code=getattr(exc, "code", "validation_error"),
                title="Cannot start download",
                message=exc.message,
                hint="Fix the task options or the relevant setting, then retry the download."
                if getattr(exc, "code", "") != "ffmpeg_missing"
                else "Install FFmpeg or set its path in Settings → Dependencies, or disable the feature that needs it.",
                retryable=False,
                detail=exc.message,
            )
            if task_id in self._queue:
                self._queue.remove(task_id)
            self._finalize_failure(task, info)
            return
        except Exception as exc:  # defensive: never let a start failure crash the app
            logger.exception("Unexpected error preparing download %s", task_id)
            info = ErrorInfo(
                code="internal_error", title="Could not start download",
                message="An unexpected error occurred while preparing this download.",
                hint="Open the task log or application log for details.", retryable=False,
                detail=redact_text(str(exc)),
            )
            if task_id in self._queue:
                self._queue.remove(task_id)
            self._finalize_failure(task, info)
            return

        runtime = _Runtime(task_id=task_id, program=program, args=argv, preview=command.display())
        started = task.with_changes(
            status=DownloadStatus.EXTRACTING,
            started_at=utcnow(),
            completed_at=None,
            error=None,
            error_code=None,
            progress=0.0,
            downloaded_bytes=0,
            total_bytes=None,
            speed=None,
            eta=None,
            current_item=None,
            queue_position=0,
            output_paths=(),
        )
        self._tasks[task_id] = started
        self._persist(started)
        self._bus.download_updated.emit(started)
        process_key = f"download:{task_id}"
        logger.info(
            "Starting download",
            extra={"event": "download.start", "task_id": task_id, "url": task.url},
        )
        logger.debug("Command: %s", runtime.preview)
        try:
            proc = self._pm.start(process_key, program, argv)
        except (YtdlStudioError, OSError, RuntimeError, ValueError, TypeError) as exc:
            info = ErrorInfo(
                code="process_start_failed", title="Could not start yt-dlp",
                message="The yt-dlp process could not be started.",
                hint="Check the yt-dlp executable and permissions in Settings → Dependencies.",
                retryable=False, detail=redact_text(str(exc)),
            )
            self._finalize_failure(started, info)
            return
        runtime.process = proc
        self._runtimes[task_id] = runtime
        proc.line.connect(lambda stream, text, tid=task_id, rt=runtime: self._on_line(tid, rt, stream, text))
        proc.finished.connect(lambda code, status, tid=task_id, rt=runtime: self._on_process_finished(tid, rt, code, status))
        proc.failed.connect(lambda message, tid=task_id: self._on_process_error(tid, message))
        self._emit_stats_now()

    def _preflight(self, options: DownloadOptions, advanced: dict[str, Any]) -> None:
        """Fail fast with clear messages when FFmpeg is required but absent."""

        needs: list[str] = []
        if options.audio_only:
            needs.append("audio extraction")
        if options.merge_output_format:
            needs.append("merging formats into a container")
        if options.recode_video:
            needs.append("video recoding")
        if options.remux_video:
            needs.append("video remuxing")
        if options.embed_thumbnail:
            needs.append("thumbnail embedding")
        if options.embed_metadata:
            needs.append("metadata embedding")
        if options.subtitles.embed:
            needs.append("subtitle embedding")
        if options.subtitles.convert_format:
            needs.append("subtitle conversion")
        post_keys = {
            "recode_video": "video recoding", "remux_video": "video remuxing",
            "postprocessor_args": "FFmpeg post-processor arguments", "post_overwrites": "",
            "split_chapters": "chapter splitting", "remove_chapters": "chapter removal",
            "force_keyframes_at_cuts": "keyframe forcing", "use_postprocessor": "custom post-processors",
            "sponsorblock_remove": "SponsorBlock removal", "convert_thumbnails": "thumbnail conversion",
            "embed_chapters": "chapter embedding", "embed_info_json": "info JSON embedding",
            "parse_metadata": "metadata parsing", "fixup": "FFmpeg fixups",
        }
        for key, label in post_keys.items():
            if not label:
                continue
            value = advanced.get(key)
            if value and (key != "fixup" or value == "force"):
                needs.append(label)
        if (options.audio_only and options.audio_format.strip().lower() not in {"", "best"}
                and self._ffmpeg.info.available and not self._ffmpeg.info.supports_audio_format(options.audio_format)):
            raise ValidationError(
                f"The installed FFmpeg build does not provide an encoder for {options.audio_format.upper()}. "
                "Choose another audio format or install a full FFmpeg build."
            )
        if needs and not self._ffmpeg.info.available:
            unique = list(dict.fromkeys(needs))
            raise YtdlStudioError(
                "FFmpeg is required for: " + ", ".join(unique) + ". " + self._ffmpeg.info.error,
                code="ffmpeg_missing",
            )

    # --------------------------------------------------------------- process I/O
    def _on_process_error(self, task_id: str, message: str) -> None:
        runtime = self._runtimes.get(task_id)
        if runtime is not None:
            runtime.error_lines.append(f"ERROR: {message}")
        logger.warning("Process error for task %s: %s", task_id, message)

    def _on_line(self, task_id: str, runtime: _Runtime, stream: str, line: str) -> None:
        if self._shutting_down or self._runtimes.get(task_id) is not runtime:
            return
        if stream == "stdout":
            runtime.stdout_tail.append(line)
        else:
            runtime.stderr_tail.append(line)
        update = runtime.parser.feed(line)
        if update is None:
            return
        if update.kind in {"progress", "item", "file"}:
            if update.kind == "progress":
                self._handle_progress(task_id, runtime, update)
            elif update.kind == "item":
                self._handle_item(task_id, runtime, update)
            elif update.kind == "file":
                self._handle_file(task_id, runtime, update)
            return
        cleaned = update.message or update.raw
        if update.kind == "error":
            runtime.error_lines.append(cleaned)
            logger.warning("yt-dlp error line for task %s: %s", task_id, cleaned)
        elif update.kind == "warning":
            logger.info("yt-dlp warning for task %s: %s", task_id, cleaned)
        elif update.kind == "postprocess":
            logger.info("yt-dlp post-processing for task %s: %s", task_id, cleaned)
            self._handle_postprocess(task_id, runtime)
        elif self._settings.get_bool("logging.capture_engine_output", True):
            logger.debug("yt-dlp [%s] %s", task_id[:8], cleaned)
        # Human-readable lines (post-processor, warnings, errors, info) go to
        # the task log panel. Machine progress lines are intentionally hidden.
        self._remember_log(task_id, cleaned)
        self._bus.task_log.emit(task_id, stream, cleaned)

    def _handle_item(self, task_id: str, runtime: _Runtime, update: ProgressUpdate) -> None:
        task = self._tasks.get(task_id)
        if task is None or task.status == DownloadStatus.PAUSED:
            return
        if runtime.item_index is not None and update.item_index is not None and update.item_index != runtime.item_index:
            runtime.completed_item_bytes += runtime.current_item_downloaded
            runtime.current_item_downloaded = 0
        if update.item_index is not None:
            runtime.item_index = update.item_index
        if update.item_count is not None:
            runtime.item_count = update.item_count
        count = runtime.item_count
        new_title = task.title
        if update.title and (count is None or count <= 1) and (not task.title or task.title == task.url):
            new_title = update.title
        updated = task.with_changes(
            current_item=runtime.item_index if (count and count > 1) else task.current_item,
            total_items=count if count is not None else task.total_items,
            title=new_title,
        )
        self._tasks[task_id] = updated
        self._bus.download_updated.emit(updated)

    def _handle_progress(self, task_id: str, runtime: _Runtime, update: ProgressUpdate) -> None:
        task = self._tasks.get(task_id)
        progress = update.progress
        if task is None or progress is None or task.status == DownloadStatus.PAUSED:
            return
        status_text = update.status or progress.status_text
        item_finished = status_text == "finished"
        if status_text == "error":
            return
        count = runtime.item_count
        index = runtime.item_index
        overall: float | None
        if (count and count > 1) and index:
            overall = overall_progress(
                progress.percent, item_index=index, item_count=count,
                item_finished=item_finished,
            )
        else:
            overall = 100.0 if item_finished else progress.percent
        new_status = task.status
        more_playlist_items = bool(count and index and count > 1 and index < count)
        if status_text == "downloading" and (
            task.status in {DownloadStatus.EXTRACTING, DownloadStatus.DOWNLOADING}
            or (task.status == DownloadStatus.PROCESSING and more_playlist_items)
        ):
            new_status = DownloadStatus.DOWNLOADING
        if (
            task.status in {DownloadStatus.EXTRACTING, DownloadStatus.DOWNLOADING}
            or (task.status == DownloadStatus.PROCESSING and more_playlist_items)
        ) and (status_text == "finished" or progress.percent == 100.0):
            new_status = DownloadStatus.PROCESSING
        if progress.downloaded_bytes is not None:
            runtime.current_item_downloaded = max(runtime.current_item_downloaded, progress.downloaded_bytes)
        downloaded = runtime.completed_item_bytes + runtime.current_item_downloaded
        total_bytes = progress.total_bytes
        new_progress = overall if overall is not None else task.progress
        speed = progress.speed if status_text == "downloading" else None
        eta = progress.eta if status_text == "downloading" else (0 if item_finished else None)
        updated = task.with_changes(
            status=new_status,
            progress=max(0.0, min(100.0, float(new_progress))),
            downloaded_bytes=max(0, int(downloaded)),
            total_bytes=int(total_bytes) if total_bytes is not None else (None if status_text == "downloading" else task.total_bytes),
            speed=speed,
            eta=eta,
            current_item=runtime.item_index if (count and count > 1) else task.current_item,
            total_items=(count if count is not None else task.total_items),
        )
        self._tasks[task_id] = updated
        self._bus.download_updated.emit(updated)
        now = time.monotonic()
        if now - runtime.last_persist >= _PROGRESS_PERSIST_INTERVAL:
            self._persist(updated)
            runtime.last_persist = now
        self._schedule_stats()

    def _handle_postprocess(self, task_id: str, runtime: _Runtime) -> None:
        task = self._tasks.get(task_id)
        if task is None or task.status in {DownloadStatus.PAUSED, DownloadStatus.CANCELLED}:
            return
        if task.status != DownloadStatus.PROCESSING:
            updated = task.with_changes(status=DownloadStatus.PROCESSING, speed=None, eta=None)
            self._tasks[task_id] = updated
            self._persist(updated)
            self._bus.download_updated.emit(updated)
            self._emit_stats_now()

    def _handle_file(self, task_id: str, runtime: _Runtime, update: ProgressUpdate) -> None:
        task = self._tasks.get(task_id)
        path = (update.filepath or "").strip()
        if task is None or not path or path in runtime.output_paths:
            return
        runtime.output_paths.append(path)
        updated = task.with_changes(output_paths=tuple(runtime.output_paths))
        self._tasks[task_id] = updated
        self._bus.download_updated.emit(updated)

    # -------------------------------------------------------------- process end
    def _on_process_finished(self, task_id: str, runtime: _Runtime, exit_code: int, exit_status: str) -> None:
        if self._runtimes.get(task_id) is not runtime:
            return
        self._runtimes.pop(task_id, None)
        if self._shutting_down:
            return
        task = self._tasks.get(task_id)
        if task is None:
            self._dispatch()
            return
        if runtime.cancel_requested or task.status == DownloadStatus.CANCELLED:
            self._dispatch()
            return
        if exit_code == 0 and exit_status == "normal":
            self._finalize_success(task, runtime)
        else:
            raw = self._collect_error_text(runtime, exit_code)
            info = classify_error(raw, exit_code=exit_code, timed_out=bool(runtime.process and runtime.process.timed_out))
            self._finalize_failure(task, info, runtime=runtime)
        self._dispatch()

    def _collect_error_text(self, runtime: _Runtime, exit_code: int) -> str:
        if runtime.error_lines:
            primary = "\n".join(runtime.error_lines[-12:])
            rest = "\n".join(list(runtime.stderr_tail)[-25:])
            return primary + ("\n" + rest if rest else "")
        stderr = "\n".join(runtime.stderr_tail)
        if stderr.strip():
            return stderr
        stdout = "\n".join(runtime.stdout_tail)
        if stdout.strip():
            return stdout
        return f"yt-dlp exited with code {exit_code}."

    def _finalize_success(self, task: DownloadTask, runtime: _Runtime) -> None:
        output_paths = tuple(dict.fromkeys(runtime.output_paths))
        actual_size = 0
        for path_str in output_paths:
            try:
                path = Path(path_str)
                if path.is_file():
                    actual_size += path.stat().st_size
            except OSError:
                continue
        downloaded = actual_size if actual_size > 0 else task.downloaded_bytes
        total = downloaded if downloaded > 0 else task.total_bytes
        primary = output_paths[0] if output_paths else ""
        file_type = task.file_type
        if primary:
            suffix = Path(primary).suffix.lower().lstrip(".")
            if suffix:
                file_type = suffix
        media_kind = task.media_kind
        if task.options.audio_only:
            media_kind = "audio"
        title = task.title
        if primary and (not title or title == task.url):
            title = Path(primary).stem or title
        total_items = task.total_items
        if len(output_paths) > 1 and (total_items is None or total_items < len(output_paths)):
            # Playlist count can legitimately exceed output count (skipped items).
            pass
        completed = task.with_changes(
            status=DownloadStatus.COMPLETED,
            progress=100.0,
            downloaded_bytes=int(downloaded),
            total_bytes=int(total) if total is not None else None,
            speed=None,
            eta=0,
            current_item=total_items if total_items else (1 if output_paths else task.current_item),
            completed_at=utcnow(),
            error=None,
            error_code=None,
            output_paths=output_paths,
            file_type=file_type,
            media_kind=media_kind,
            title=title,
        )
        self._tasks[task.id] = completed
        self._persist(completed)
        logger.info(
            "Download completed",
            extra={"event": "download.completed", "task_id": task.id, "url": task.url},
        )
        self._bus.download_updated.emit(completed)
        self._emit_stats_now()
        if output_paths:
            count_note = f" · {len(output_paths)} files" if len(output_paths) > 1 else ""
            self._bus.notification.emit("success", "Download complete", f"{completed.display_title}{count_note}")
        else:
            self._bus.notification.emit("info", "yt-dlp finished", f"{completed.display_title} produced no output files.")

    def _finalize_failure(self, task: DownloadTask, info: ErrorInfo, *, runtime: _Runtime | None = None) -> None:
        """Apply retry policy or mark failed; never raises."""

        policy = RetryPolicy.from_settings(
            self._settings.get_bool("download.auto_retry", True),
            self._settings.get_int("download.max_retries", 3),
        )
        error_text = f"{info.title}: {info.message} {info.hint}".strip()
        error_text = clean_diagnostic(error_text, max_chars=1200)
        logger.warning(
            "Download failed [%s]: %s | %s",
            task.id, info.code, info.detail or info.message,
            extra={"event": "download.failed", "task_id": task.id, "url": task.url},
        )
        if runtime is not None and runtime.error_lines:
            logger.info("yt-dlp error output for %s: %s", task.id, "\n".join(runtime.error_lines[-10:]))
        if policy.should_retry(retryable=info.retryable, retries_used=task.retry_count):
            retry_number = task.retry_count + 1
            delay = policy.delay_for(retry_number)
            pending = task.with_changes(
                status=DownloadStatus.PENDING,
                retry_count=retry_number,
                progress=0.0,
                downloaded_bytes=0,
                total_bytes=None,
                speed=None,
                eta=None,
                current_item=None,
                started_at=None,
                completed_at=None,
                error=f"{info.title}: {info.message} Retrying in {max(1, round(delay))}s ({retry_number}/{policy.max_retries}).",
                error_code=info.code,
                output_paths=(),
            )
            self._tasks[task.id] = pending
            if not self._queue.contains(task.id):
                self._queue.enqueue(task.id)
                self._sync_queue_positions(emit=False)
            self._deferred[task.id] = time.monotonic() + delay
            self._persist(pending)
            self._bus.download_updated.emit(pending)
            self._bus.queue_changed.emit()
            self._schedule_stats()
            logger.info("Scheduled automatic retry %s/%s in %.1fs", retry_number, policy.max_retries, delay)
            if delay <= 0:
                QTimer.singleShot(0, lambda tid=task.id: self._retry_timer_fired(tid))
            else:
                QTimer.singleShot(int(delay * 1000) + 25, lambda tid=task.id: self._retry_timer_fired(tid))
            return
        failed = task.with_changes(
            status=DownloadStatus.FAILED,
            speed=None,
            eta=None,
            completed_at=utcnow(),
            error=error_text,
            error_code=info.code,
            queue_position=0,
        )
        self._tasks[task.id] = failed
        self._persist(failed)
        self._bus.download_updated.emit(failed)
        self._emit_stats_now()
        self._bus.notification.emit("error", info.title, f"{failed.display_title}: {info.message}")

    def _retry_timer_fired(self, task_id: str) -> None:
        if self._shutting_down:
            return
        self._deferred.pop(task_id, None)
        if not self._queue.contains(task_id):
            return
        task = self._tasks.get(task_id)
        if task is None or task.status != DownloadStatus.PENDING:
            return
        self._dispatch()

    # ------------------------------------------------------------------ controls
    def pause_task(self, task_id: str) -> tuple[bool, str]:
        task = self._tasks.get(task_id)
        if task is None:
            return False, "Download task not found."
        if task.status not in {DownloadStatus.EXTRACTING, DownloadStatus.DOWNLOADING}:
            return False, "Only downloading or extracting tasks can be paused."
        if not self._pm.supports_pause:
            return False, "Pausing is not supported on Windows. Cancel the download and retry it later; partial files resume."
        runtime = self._runtimes.get(task_id)
        if runtime is None or runtime.process is None:
            return False, "The download process is not running."
        if not self._pm.suspend(f"download:{task_id}"):
            return False, "The download process could not be paused."
        runtime.previous_status = task.status
        paused = task.with_changes(status=DownloadStatus.PAUSED, speed=None, eta=None)
        self._tasks[task_id] = paused
        self._persist(paused)
        self._bus.download_updated.emit(paused)
        self._emit_stats_now()
        return True, "Paused"

    def resume_task(self, task_id: str) -> tuple[bool, str]:
        task = self._tasks.get(task_id)
        if task is None:
            return False, "Download task not found."
        if task.status != DownloadStatus.PAUSED:
            return False, "This task is not paused."
        if not self._pm.supports_pause:
            return False, "Resuming is not supported on this platform."
        runtime = self._runtimes.get(task_id)
        if runtime is None or runtime.process is None:
            return False, "The paused process is no longer available."
        if not self._pm.resume(f"download:{task_id}"):
            return False, "The download process could not be resumed."
        status = runtime.previous_status or DownloadStatus.DOWNLOADING
        runtime.previous_status = None
        resumed = task.with_changes(status=status)
        self._tasks[task_id] = resumed
        self._persist(resumed)
        self._bus.download_updated.emit(resumed)
        self._emit_stats_now()
        return True, "Resumed"

    def cancel_task(self, task_id: str) -> bool:
        task = self._tasks.get(task_id)
        if task is None:
            return False
        if task.status == DownloadStatus.PENDING:
            self._queue.remove(task_id)
            self._deferred.pop(task_id, None)
            cancelled = task.with_changes(
                status=DownloadStatus.CANCELLED, completed_at=utcnow(),
                error="Cancelled before the download started.", error_code="cancelled",
                speed=None, eta=None,
            )
            self._tasks[task_id] = cancelled
            self._persist(cancelled)
            self._bus.download_updated.emit(cancelled)
            self._sync_queue_positions(emit=True)
            self._emit_stats_now()
            return True
        if not (task.status.is_active or task.status == DownloadStatus.PAUSED):
            return False
        runtime = self._runtimes.get(task_id)
        cancelled = task.with_changes(
            status=DownloadStatus.CANCELLED, completed_at=utcnow(),
            error="Cancelled by user.", error_code="cancelled", speed=None, eta=None,
        )
        self._tasks[task_id] = cancelled
        if runtime is not None:
            runtime.cancel_requested = True
            process_key = f"download:{task_id}"
            if task.status == DownloadStatus.PAUSED:
                self._pm.resume(process_key)
            self._pm.terminate(process_key, grace_ms=3000)
        self._persist(cancelled)
        self._bus.download_updated.emit(cancelled)
        self._emit_stats_now()
        self._dispatch()
        return True

    def retry_task(self, task_id: str) -> DownloadTask:
        task = self._tasks.get(task_id)
        if task is None:
            raise InvalidTaskStateError("Download task not found.")
        if task.status not in {DownloadStatus.FAILED, DownloadStatus.CANCELLED}:
            raise InvalidTaskStateError("Only failed or cancelled downloads can be retried. Use Redownload for completed items.")
        if not is_valid_url(task.url):
            raise ValidationError("This task's URL is not valid.")
        self._prepare_output_dir(task.options)
        pending = task.with_changes(
            status=DownloadStatus.PENDING,
            progress=0.0,
            downloaded_bytes=0,
            total_bytes=None,
            speed=None,
            eta=None,
            current_item=None,
            error=None,
            error_code=None,
            started_at=None,
            completed_at=None,
            retry_count=0,
            output_paths=(),
        )
        self._tasks[task_id] = pending
        self._queue.enqueue(task_id)
        self._deferred.pop(task_id, None)
        self._sync_queue_positions(emit=False)
        self._persist(pending)
        self._bus.download_updated.emit(pending)
        self._bus.queue_changed.emit()
        self._emit_stats_now()
        self._dispatch()
        return pending

    def redownload(self, task_id: str) -> list[DownloadTask]:
        task = self._tasks.get(task_id)
        if task is None:
            raise InvalidTaskStateError("Download task not found.")
        return self.enqueue([task.url], task.options, seeds={task.url: task})

    def remove_pending(self, task_id: str) -> bool:
        task = self._tasks.get(task_id)
        if task is None:
            return False
        if task.status != DownloadStatus.PENDING:
            raise InvalidTaskStateError("Only queued downloads can be removed from the queue. Cancel active downloads first.")
        if self._queue.contains(task_id):
            self._queue.remove(task_id)
        self._deferred.pop(task_id, None)
        self._repo.delete(task_id)
        self._tasks.pop(task_id, None)
        self._task_logs.pop(task_id, None)
        self._sync_queue_positions(emit=True)
        self._bus.download_removed.emit(task_id)
        self._emit_stats_now()
        return True

    def delete_history(self, task_id: str, *, delete_file: bool = False) -> tuple[bool, str]:
        """Remove a terminal history record; optionally delete its media files.

        Media files are only touched when ``delete_file`` is True, which the UI
        requires the user to confirm explicitly.
        """

        task = self._tasks.get(task_id)
        if task is None:
            return False, "Download task not found."
        if not task.status.is_terminal:
            raise InvalidTaskStateError("Active downloads cannot be removed from history. Cancel them first.")
        deleted_files: list[str] = []
        failures: list[str] = []
        if delete_file:
            for path_str in dict.fromkeys(task.output_paths):
                path = Path(path_str)
                try:
                    if path.is_symlink() or path.is_file():
                        path.unlink()
                        deleted_files.append(path_str)
                    elif path.exists():
                        failures.append(f"{path} is not a regular file and was not deleted.")
                except OSError as exc:
                    failures.append(f"{path}: {exc}")
            if failures:
                return False, "History was kept because some files could not be deleted:\n" + "\n".join(failures)
        self._repo.delete(task_id)
        self._tasks.pop(task_id, None)
        self._task_logs.pop(task_id, None)
        self._bus.download_removed.emit(task_id)
        self._emit_stats_now()
        if delete_file and deleted_files:
            return True, f"Removed history entry and deleted {len(deleted_files)} file(s)."
        return True, "Removed history entry. Media files were not deleted."

    def move_in_queue(self, task_id: str, direction: int) -> bool:
        """Move a queued task up (negative) or down (positive)."""

        if direction == 0:
            return False
        task = self._tasks.get(task_id)
        if task is None or task.status != DownloadStatus.PENDING:
            return False
        moved = self._queue.move_up(task_id) if direction < 0 else self._queue.move_down(task_id)
        if moved:
            self._sync_queue_positions(emit=True)
        return moved

    def prioritize_task(self, task_id: str) -> bool:
        """Move a queued task to the front and start it if a slot is free."""

        task = self._tasks.get(task_id)
        if task is None or task.status != DownloadStatus.PENDING:
            return False
        if not self._queue.contains(task_id):
            return False
        ids = self._queue.ids()
        if ids and ids[0] == task_id:
            self._deferred.pop(task_id, None)
            self._dispatch()
            return True
        order = [task_id, *[other for other in ids if other != task_id]]
        self._queue.move_to(order)
        self._deferred.pop(task_id, None)
        self._sync_queue_positions(emit=True)
        self._dispatch()
        return True

    # --------------------------------------------------------------- persistence
    def _persist(self, task: DownloadTask) -> None:
        try:
            self._repo.update(task)
        except Exception:
            logger.exception("Could not persist task %s", task.id)

    def _sync_queue_positions(self, *, emit: bool) -> None:
        changed_tasks: list[DownloadTask] = []
        for index, task_id in enumerate(self._queue.ids(), start=1):
            task = self._tasks.get(task_id)
            if task is None:
                continue
            if task.queue_position != index:
                updated = task.with_changes(queue_position=index)
                self._tasks[task_id] = updated
                changed_tasks.append(updated)
        if changed_tasks:
            try:
                self._repo.update_many(changed_tasks)
            except Exception:
                logger.exception("Could not persist queue positions")
        if emit and changed_tasks:
            self._bus.queue_changed.emit()

    def _emit_stats_now(self) -> None:
        self._bus.stats_changed.emit()

    def _schedule_stats(self) -> None:
        if self._stats_timer_active or self._shutting_down:
            return
        self._stats_timer_active = True
        QTimer.singleShot(_STATS_THROTTLE_MS, self._emit_stats_delayed)

    def _emit_stats_delayed(self) -> None:
        self._stats_timer_active = False
        if not self._shutting_down:
            self._bus.stats_changed.emit()

    # ------------------------------------------------------------------ shutdown
    def shutdown(self, *, grace_ms: int = 2000) -> None:
        """Persist active work as queued (for resume on next launch) and stop children."""

        if self._shutting_down:
            return
        self._shutting_down = True
        interrupted: list[tuple[DownloadTask, _Runtime]] = []
        for task_id, runtime in list(self._runtimes.items()):
            task = self._tasks.get(task_id)
            if task is None:
                continue
            if runtime.cancel_requested or task.status == DownloadStatus.CANCELLED:
                runtime.cancel_requested = True
                continue
            pending = task.with_changes(
                status=DownloadStatus.PENDING,
                progress=0.0,
                downloaded_bytes=0,
                total_bytes=None,
                speed=None,
                eta=None,
                current_item=None,
                error=None,
                error_code=None,
                started_at=None,
                completed_at=None,
                output_paths=(),
            )
            self._tasks[task_id] = pending
            self._persist(pending)
            interrupted.append((pending, runtime))
        # Preserve order: interrupted active downloads first (by start time),
        # then downloads that were already waiting in the persistent queue.
        interrupted_ids = [task.id for task, _ in interrupted]
        existing_pending = [tid for tid in self._queue.ids() if tid not in set(interrupted_ids)]
        ordered = [*interrupted_ids, *existing_pending]
        for index, task_id in enumerate(ordered, start=1):
            task = self._tasks.get(task_id)
            if task is not None and task.status == DownloadStatus.PENDING:
                updated = task.with_changes(queue_position=index)
                self._tasks[task_id] = updated
                self._persist(updated)
        self._deferred.clear()
        # ProcessManager is shared with CLI/metadata probes; at shutdown all
        # children should stop. Paused (SIGSTOP) groups are resumed first.
        for task_id, runtime in interrupted:
            if self._tasks.get(task_id) and runtime.previous_status:
                self._pm.resume(f"download:{task_id}")
        self._pm.terminate_all(grace_ms=grace_ms)
        self._runtimes.clear()
