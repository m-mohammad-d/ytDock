"""Database engine/session lifecycle."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.orm import Session, sessionmaker

from ytdl_studio.core.exceptions import DatabaseError
from ytdl_studio.database.models import Base

SCHEMA_VERSION = 2


class Database:
    """Owns the SQLAlchemy engine and session factory for one SQLite file."""

    def __init__(self, path: Path | str, *, echo: bool = False) -> None:
        self.path = Path(path) if str(path) != ":memory:" else None
        if self.path is None:
            url = "sqlite+pysqlite:///:memory:"
        else:
            assert self.path is not None
            self.path.parent.mkdir(parents=True, exist_ok=True)
            url = URL.create("sqlite+pysqlite", database=str(self.path))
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
            with self.engine.begin() as connection:
                current = connection.execute(text("PRAGMA user_version")).scalar_one()
                if current > SCHEMA_VERSION:
                    raise DatabaseError("This database requires a newer version of YTDL Studio.")
                Base.metadata.create_all(connection)
                if current < SCHEMA_VERSION:
                    self._migrate(connection, current)
                    connection.execute(text(f"PRAGMA user_version = {SCHEMA_VERSION}"))
        except DatabaseError:
            self.engine.dispose()
            raise
        except Exception as exc:  # pragma: no cover - surfaced as domain error
            raise DatabaseError(f"Could not initialise database: {exc}") from exc

    def _migrate(self, connection, current: int) -> None:
        del current
        columns = {
            row[1]
            for row in connection.execute(text("PRAGMA table_info(downloads)")).fetchall()
        }
        if "items_json" not in columns:
            connection.execute(
                text("ALTER TABLE downloads ADD COLUMN items_json TEXT NOT NULL DEFAULT '[]'")
            )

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
