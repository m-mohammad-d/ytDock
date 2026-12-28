"""SQLAlchemy ORM models for downloads and key/value settings."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class DownloadRecord(Base):
    __tablename__ = "downloads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    extractor: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    uploader: Mapped[str] = mapped_column(Text, nullable=False, default="")
    thumbnail_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    output_dir: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    downloaded_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    speed: Mapped[float | None] = mapped_column(Float, nullable=True)
    eta: Mapped[int | None] = mapped_column(Integer, nullable=True)
    current_item: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_items: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    queue_position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, index=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    options_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    output_paths_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    items_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    file_type: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    media_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="video")

    __table_args__ = (
        Index("ix_downloads_status_queue", "status", "queue_position"),
        Index("ix_downloads_normalized_url", "normalized_url"),
    )


class SettingRecord(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(160), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
