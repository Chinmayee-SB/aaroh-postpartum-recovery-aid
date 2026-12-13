"""SQLite engine and sessions. WAL mode and foreign keys are on for every connection."""

from collections.abc import Iterator
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings

_engine: Engine | None = None


def _make_engine(url: str) -> Engine:
    engine = create_engine(url, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn: Any, _record: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=5000")  # wait instead of failing on a locked DB
        cur.close()

    return engine


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = _make_engine(get_settings().database_url)
    return _engine


def set_engine(url: str) -> Engine:
    """Point the app at another database (used by tests)."""
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = _make_engine(url)
    return _engine


# Columns added after a table was first created: (table, column, SQL type).
# create_all() never alters existing tables, so these are added here.
_ADDED_COLUMNS = [
    ("observation", "code", "VARCHAR"),
    ("mother", "channel", "VARCHAR NOT NULL DEFAULT 'simulator'"),
    ("mother", "onboarding_step", "VARCHAR"),
    ("mother", "checkin_pending_at", "DATETIME"),
    ("mother", "pending_action", "VARCHAR"),
    ("message", "attachment", "VARCHAR"),
    ("mother", "support_from", "DATE"),
    ("alert", "contacted_at", "DATETIME"),
    ("alert", "contacted_by", "VARCHAR"),
    ("alert", "resolution", "VARCHAR"),
]


def init_db() -> None:
    import app.models  # noqa: F401  (registers every table on the metadata)

    engine = get_engine()
    SQLModel.metadata.create_all(engine)
    with engine.begin() as conn:
        for table, column, sql_type in _ADDED_COLUMNS:
            existing = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
            if column not in existing:
                conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}")


def get_session() -> Iterator[Session]:
    """FastAPI dependency."""
    with Session(get_engine()) as session:
        yield session
