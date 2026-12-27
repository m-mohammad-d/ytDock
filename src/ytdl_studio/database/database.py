"""Database engine/session lifecycle."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from ytdl_studio.core.exceptions import DatabaseError
from ytdl_studio.database.models import Base

SCHEMA_VERSION = 1


class Database:
    """Owns the SQLAlchemy engine and session factory for one SQLite file."""

    def __init__(self, path: Path | str, *, echo: bool = False) -> None:
        self.path = Path(path) if str(path) != ":memory:" else None
        if path == ":memory:":
            url = "sqlite+pysqlite:///:memory:"
        else:
            assert self.path is not None
            self.path.parent.mkdir(parents=True, exist_ok=True)
            url = f"sqlite+pysqlite:///{self.path}"
        self.engine: Engine = create_engine(
            url,
            echo=echo,
            future=True,
            connect_args={"check_same_thread": False, "timeout": 15},
        )
        self._configure_sqlite()
        self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False, class_=Session)
        self._initialise_schema()

    def _configure_sqlite(self) -> None:
        @event.listens_for(self.engine, "connect")
        def _set_pragmas(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=15000")
                if self.path is not None:
                    cursor.execute("PRAGMA journal_mode=WAL")
                    cursor.execute("PRAGMA synchronous=NORMAL")
            finally:
                cursor.close()

    def _initialise_schema(self) -> None:
        try:
            Base.metadata.create_all(self.engine)
            with self.engine.begin() as connection:
                connection.execute(text(f"PRAGMA user_version = {SCHEMA_VERSION}"))
        except Exception as exc:  # pragma: no cover - surfaced as domain error
            raise DatabaseError(f"Could not initialise database: {exc}") from exc

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def dispose(self) -> None:
        self.engine.dispose()
