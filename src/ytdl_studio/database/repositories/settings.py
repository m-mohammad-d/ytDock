"""Key/value settings repository (values stored as JSON)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from ytdl_studio.database.database import Database
from ytdl_studio.database.models import SettingRecord

_MISSING = object()


class SettingsRepository:
    def __init__(self, database: Database) -> None:
        self._db = database

    def get(self, key: str, default: Any = None) -> Any:
        with self._db.session() as session:
            record = session.get(SettingRecord, key)
            if record is None:
                return default
            try:
                return json.loads(record.value_json)
            except (ValueError, TypeError):
                return default

    def set(self, key: str, value: Any) -> None:
        encoded = json.dumps(value, ensure_ascii=False)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        with self._db.session() as session:
            record = session.get(SettingRecord, key)
            if record is None:
                session.add(SettingRecord(key=key, value_json=encoded, updated_at=now))
            else:
                record.value_json = encoded
                record.updated_at = now

    def get_all(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        with self._db.session() as session:
            for record in session.scalars(select(SettingRecord)).all():
                try:
                    result[record.key] = json.loads(record.value_json)
                except (ValueError, TypeError):
                    continue
        return result

    def delete(self, key: str) -> None:
        with self._db.session() as session:
            record = session.get(SettingRecord, key)
            if record is not None:
                session.delete(record)
