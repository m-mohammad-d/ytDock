"""Download history / queue repository."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select

from ytdl_studio.database.database import Database
from ytdl_studio.database.models import DownloadRecord
from ytdl_studio.downloads.models import (
    ActivityPoint,
    DownloadItem,
    DownloadOptions,
    DownloadStatus,
    DownloadTask,
    HistoryFilter,
    QueueSummary,
)
from ytdl_studio.utils.formatting import from_storage_datetime, to_storage_datetime

_ACTIVE_OR_QUEUED = (
    DownloadStatus.PENDING.value,
    DownloadStatus.EXTRACTING.value,
    DownloadStatus.DOWNLOADING.value,
    DownloadStatus.PROCESSING.value,
    DownloadStatus.PAUSED.value,
)


def record_to_task(record: DownloadRecord) -> DownloadTask:
    try:
        output_paths = tuple(str(p) for p in json.loads(record.output_paths_json or "[]"))
    except (ValueError, TypeError):
        output_paths = ()
    try:
        raw_items = json.loads(getattr(record, "items_json", "[]") or "[]")
    except (ValueError, TypeError):
        raw_items = []
    items = tuple(
        DownloadItem.from_dict(item) for item in raw_items if isinstance(item, dict)
    ) if isinstance(raw_items, list) else ()
    return DownloadTask(
        id=record.id,
        url=record.url,
        title=record.title,
        status=_coerce_status(record.status),
        options=DownloadOptions.from_json(record.options_json),
        output_dir=record.output_dir,
        extractor=record.extractor,
        thumbnail_url=record.thumbnail_url,
        progress=float(record.progress or 0.0),
        downloaded_bytes=int(record.downloaded_bytes or 0),
        total_bytes=record.total_bytes,
        speed=record.speed,
        eta=record.eta,
        current_item=record.current_item,
        total_items=record.total_items,
        error=record.error,
        error_code=record.error_code,
        created_at=from_storage_datetime(record.created_at),
        started_at=from_storage_datetime(record.started_at),
        completed_at=from_storage_datetime(record.completed_at),
        queue_position=int(record.queue_position or 0),
        retry_count=int(record.retry_count or 0),
        output_paths=output_paths,
        uploader=record.uploader or "",
        duration=record.duration,
        file_type=record.file_type or "",
        media_kind=record.media_kind or "video",
        items=items,
    )


def _coerce_status(value: str) -> DownloadStatus:
    try:
        return DownloadStatus(value)
    except ValueError:
        return DownloadStatus.FAILED


def _apply_task(record: DownloadRecord, task: DownloadTask) -> None:
    record.url = task.url
    record.title = task.title
    record.extractor = task.extractor
    record.uploader = task.uploader
    record.thumbnail_url = task.thumbnail_url
    record.output_dir = task.output_dir or task.options.output_dir
    record.status = task.status.value
    record.progress = task.progress
    record.downloaded_bytes = task.downloaded_bytes
    record.total_bytes = task.total_bytes
    record.speed = task.speed
    record.eta = task.eta
    record.current_item = task.current_item
    record.total_items = task.total_items
    record.error = task.error
    record.error_code = task.error_code
    record.created_at = to_storage_datetime(task.created_at) or datetime.now(UTC).replace(tzinfo=None)
    record.started_at = to_storage_datetime(task.started_at)
    record.completed_at = to_storage_datetime(task.completed_at)
    record.queue_position = task.queue_position
    record.retry_count = task.retry_count
    record.options_json = task.options.to_json()
    record.output_paths_json = json.dumps(list(task.output_paths), ensure_ascii=False)
    record.items_json = json.dumps([item.to_dict() for item in task.items], ensure_ascii=False)
    record.duration = task.duration
    record.file_type = task.file_type
    record.media_kind = task.media_kind


class DownloadRepository:
    """CRUD, queue, history filtering, and aggregate statistics."""

    def __init__(self, database: Database) -> None:
        self._db = database

    # ------------------------------------------------------------------ writes
    def add(self, task: DownloadTask) -> None:
        with self._db.session() as session:
            record = DownloadRecord(
                id=task.id,
                url=task.url,
                normalized_url=_normalize(task.url),
                created_at=to_storage_datetime(task.created_at) or datetime.now(UTC).replace(tzinfo=None),
            )
            _apply_task(record, task)
            session.add(record)

    def update(self, task: DownloadTask) -> None:
        with self._db.session() as session:
            record = session.get(DownloadRecord, task.id)
            if record is None:
                raise KeyError(task.id)
            _apply_task(record, task)

    def delete(self, task_id: str) -> bool:
        with self._db.session() as session:
            record = session.get(DownloadRecord, task_id)
            if record is None:
                return False
            session.delete(record)
            return True

    def update_many(self, tasks: list[DownloadTask]) -> None:
        with self._db.session() as session:
            for task in tasks:
                record = session.get(DownloadRecord, task.id)
                if record is not None:
                    _apply_task(record, task)

    # ------------------------------------------------------------------- reads
    def get(self, task_id: str) -> DownloadTask | None:
        with self._db.session() as session:
            record = session.get(DownloadRecord, task_id)
            return record_to_task(record) if record else None

    def list_all(self) -> list[DownloadTask]:
        with self._db.session() as session:
            records = session.scalars(
                select(DownloadRecord).order_by(DownloadRecord.created_at.desc())
            ).all()
            return [record_to_task(r) for r in records]

    def list_pending(self) -> list[DownloadTask]:
        with self._db.session() as session:
            records = session.scalars(
                select(DownloadRecord)
                .where(DownloadRecord.status == DownloadStatus.PENDING.value)
                .order_by(DownloadRecord.queue_position.asc(), DownloadRecord.created_at.asc())
            ).all()
            return [record_to_task(r) for r in records]

    def list_library(self) -> list[DownloadTask]:
        with self._db.session() as session:
            records = session.scalars(
                select(DownloadRecord)
                .where(DownloadRecord.status == DownloadStatus.COMPLETED.value)
                .order_by(DownloadRecord.completed_at.desc(), DownloadRecord.created_at.desc())
            ).all()
            return [record_to_task(r) for r in records]

    def find_duplicate(self, url: str, *, exclude_id: str | None = None) -> DownloadTask | None:
        """Return an active or queued task for the same normalized URL."""

        normalized = _normalize(url)
        with self._db.session() as session:
            stmt = select(DownloadRecord).where(
                DownloadRecord.normalized_url == normalized,
                DownloadRecord.status.in_(_ACTIVE_OR_QUEUED),
            )
            if exclude_id:
                stmt = stmt.where(DownloadRecord.id != exclude_id)
            record = session.scalars(stmt.limit(1)).first()
            return record_to_task(record) if record else None

    def max_queue_position(self) -> int:
        with self._db.session() as session:
            value = session.scalar(select(func.max(DownloadRecord.queue_position)))
            return int(value) if value is not None else 0

    def min_queue_position(self) -> int:
        with self._db.session() as session:
            value = session.scalar(select(func.min(DownloadRecord.queue_position)))
            return int(value) if value is not None else 0

    def list_history(self, filters: HistoryFilter | None = None) -> list[DownloadTask]:
        filters = filters or HistoryFilter()
        stmt = select(DownloadRecord)
        if filters.search.strip():
            pattern = f"%{filters.search.strip()}%"
            stmt = stmt.where(
                or_(
                    DownloadRecord.title.ilike(pattern),
                    DownloadRecord.url.ilike(pattern),
                    DownloadRecord.uploader.ilike(pattern),
                    DownloadRecord.extractor.ilike(pattern),
                )
            )
        if filters.statuses:
            stmt = stmt.where(DownloadRecord.status.in_([s.value for s in filters.statuses]))
        if filters.extractors:
            stmt = stmt.where(DownloadRecord.extractor.in_(list(filters.extractors)))
        if filters.file_types:
            stmt = stmt.where(DownloadRecord.file_type.in_(list(filters.file_types)))
        if filters.date_from is not None:
            stmt = stmt.where(DownloadRecord.created_at >= to_storage_datetime(filters.date_from))
        if filters.date_to is not None:
            stmt = stmt.where(DownloadRecord.created_at <= to_storage_datetime(filters.date_to))
        sort_columns = {
            "created_at": DownloadRecord.created_at,
            "completed_at": DownloadRecord.completed_at,
            "title": DownloadRecord.title,
            "status": DownloadRecord.status,
            "downloaded_bytes": DownloadRecord.downloaded_bytes,
            "extractor": DownloadRecord.extractor,
            "file_type": DownloadRecord.file_type,
        }
        column = sort_columns.get(filters.sort_by, DownloadRecord.created_at)
        stmt = stmt.order_by(column.desc() if filters.descending else column.asc(), DownloadRecord.id.asc())
        with self._db.session() as session:
            return [record_to_task(r) for r in session.scalars(stmt).all()]

    def distinct_extractors(self) -> list[str]:
        with self._db.session() as session:
            values = session.scalars(
                select(DownloadRecord.extractor).where(DownloadRecord.extractor != "").distinct().order_by(DownloadRecord.extractor)
            ).all()
            return [str(v) for v in values]

    def distinct_file_types(self) -> list[str]:
        with self._db.session() as session:
            values = session.scalars(
                select(DownloadRecord.file_type).where(DownloadRecord.file_type != "").distinct().order_by(DownloadRecord.file_type)
            ).all()
            return [str(v) for v in values]

    def stats(self) -> QueueSummary:
        with self._db.session() as session:
            rows = session.execute(
                select(DownloadRecord.status, func.count(), func.coalesce(func.sum(DownloadRecord.downloaded_bytes), 0))
                .group_by(DownloadRecord.status)
            ).all()
        counts = {str(status): (int(count), int(total)) for status, count, total in rows}
        completed = counts.get(DownloadStatus.COMPLETED.value, (0, 0))
        active = sum(counts.get(s.value, (0, 0))[0] for s in (DownloadStatus.EXTRACTING, DownloadStatus.DOWNLOADING, DownloadStatus.PROCESSING))
        paused = counts.get(DownloadStatus.PAUSED.value, (0, 0))[0]
        pending = counts.get(DownloadStatus.PENDING.value, (0, 0))[0]
        failed = counts.get(DownloadStatus.FAILED.value, (0, 0))[0]
        cancelled = counts.get(DownloadStatus.CANCELLED.value, (0, 0))[0]
        total = sum(v[0] for v in counts.values())
        return QueueSummary(
            total=total,
            completed=completed[0],
            active=active,
            failed=failed,
            pending=pending,
            paused=paused,
            cancelled=cancelled,
            total_bytes=completed[1],
            aggregate_speed=0.0,
        )

    def activity(self, *, days: int = 14, now: datetime | None = None) -> list[ActivityPoint]:
        """Daily counts of completed/failed downloads and completed bytes."""

        now = now or datetime.now(UTC)
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        start_date = (now - timedelta(days=days - 1)).date()
        cutoff = datetime(start_date.year, start_date.month, start_date.day, tzinfo=UTC)
        buckets: dict[str, dict[str, int]] = {}
        for offset in range(days):
            day = (start_date + timedelta(days=offset)).isoformat()
            buckets[day] = {"completed": 0, "failed": 0, "bytes": 0}
        with self._db.session() as session:
            records = session.scalars(
                select(DownloadRecord).where(
                    or_(
                        DownloadRecord.completed_at >= to_storage_datetime(cutoff),
                        DownloadRecord.created_at >= to_storage_datetime(cutoff),
                    )
                )
            ).all()
        for record in records:
            status = record.status
            if status == DownloadStatus.COMPLETED.value:
                stamp = from_storage_datetime(record.completed_at or record.created_at)
                if stamp is None:
                    continue
                day = stamp.astimezone(UTC).date().isoformat()
                if day in buckets:
                    buckets[day]["completed"] += 1
                    buckets[day]["bytes"] += int(record.downloaded_bytes or 0)
            elif status == DownloadStatus.FAILED.value:
                stamp = from_storage_datetime(record.created_at)
                if stamp is None:
                    continue
                day = stamp.astimezone(UTC).date().isoformat()
                if day in buckets:
                    buckets[day]["failed"] += 1
        return [
            ActivityPoint(day=day, completed=data["completed"], failed=data["failed"], bytes_downloaded=data["bytes"])
            for day, data in sorted(buckets.items())
        ]


def _normalize(url: str) -> str:
    from ytdl_studio.utils.validation import normalize_url

    return normalize_url(url)
