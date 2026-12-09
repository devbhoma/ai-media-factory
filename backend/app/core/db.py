from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings

_engine = None
SessionLocal = None


def _enable_sqlite(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


def init_engine(url: str | None = None):
    global _engine, SessionLocal
    database_url = url or get_settings().database_url
    if database_url.startswith("sqlite"):
        connect_args = {"check_same_thread": False, "timeout": 30}
        poolclass = StaticPool if ":memory:" in database_url else None
        kwargs = {"connect_args": connect_args}
        if poolclass is not None:
            kwargs["poolclass"] = poolclass
        _engine = create_engine(database_url, **kwargs)
        event.listen(_engine, "connect", _enable_sqlite)
    else:
        _engine = create_engine(database_url, pool_pre_ping=True)
    SessionLocal = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def get_engine():
    if _engine is None:
        init_engine()
    return _engine


def get_session():
    if SessionLocal is None:
        init_engine()
    return SessionLocal()
