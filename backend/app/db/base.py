"""Database engine, session factory and FastAPI dependency."""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.db.models import Base


def _make_engine(url: str) -> Engine:
    kwargs: dict = {"pool_pre_ping": True, "echo": settings.sql_echo}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(url, **kwargs)


def _masked_target(url: str) -> str:
    """Connection target without the secret — for the startup log.

    Shows the password *length* so a truncated paste is obvious without ever
    printing the password itself.
    """
    try:
        from sqlalchemy.engine import make_url

        parsed = make_url(url)
        return (
            f"{parsed.drivername}://{parsed.username}@{parsed.host}:{parsed.port}"
            f"/{parsed.database} (password length {len(parsed.password or '')})"
        )
    except Exception as exc:  # pragma: no cover - diagnostic only
        return f"unparseable DATABASE_URL ({type(exc).__name__})"


engine = _make_engine(settings.database_url)

import logging  # noqa: E402

logging.getLogger("twiggy.db").info("DB target: %s", _masked_target(settings.database_url))
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection, _record):  # pragma: no cover - dialect hook
    """Enable FK enforcement + WAL on SQLite so behaviour matches Postgres."""
    if type(dbapi_connection).__module__.startswith("sqlite3"):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.close()


def init_db() -> None:
    """Create tables. Alembic migrations are the production path; this keeps
    local dev and the test suite instant."""
    Base.metadata.create_all(bind=engine)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
