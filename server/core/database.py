"""Unified SQLAlchemy 2.0 database engine, WAL configuration, and transaction scope."""

from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import threading
from typing import Dict, Iterator, Optional

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Shared SQLAlchemy declarative base for persistent application models."""


_ENGINE_LOCK = threading.Lock()
_ENGINES: Dict[str, Engine] = {}
_SESSION_FACTORIES: Dict[str, sessionmaker[Session]] = {}


def resolve_database_url(
    root_dir: Path,
    relative_sqlite_path: str = "engines/discovery/data/discovery.db",
) -> str:
    """Returns DATABASE_URL override or defaults to a local SQLite database inside `root_dir`."""
    env_url = os.environ.get("RFP_DATABASE_URL", "").strip() or os.environ.get("DATABASE_URL", "").strip()
    if env_url:
        return env_url
    db_path = (root_dir / relative_sqlite_path).resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{db_path.as_posix()}"


def _configure_sqlite_connection(dbapi_conn: object, _record: object) -> None:
    cursor = dbapi_conn.cursor()  # type: ignore[attr-defined]
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()


def get_engine(root_dir: Path, database_url: Optional[str] = None) -> Engine:
    """Returns a thread-safe cached SQLAlchemy Engine with SQLite WAL safety."""
    url = database_url or resolve_database_url(root_dir)
    with _ENGINE_LOCK:
        if url in _ENGINES:
            return _ENGINES[url]

        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        engine = create_engine(
            url,
            future=True,
            pool_pre_ping=True,
            connect_args=connect_args,
        )
        if url.startswith("sqlite"):
            event.listen(engine, "connect", _configure_sqlite_connection)

        _ENGINES[url] = engine
        _SESSION_FACTORIES[url] = sessionmaker(
            bind=engine,
            autoflush=False,
            expire_on_commit=False,
        )
        return engine


def init_database(root_dir: Path, database_url: Optional[str] = None) -> Engine:
    """Creates all registered Base tables safely if they do not exist."""
    engine = get_engine(root_dir, database_url=database_url)
    Base.metadata.create_all(bind=engine)
    return engine


@contextmanager
def session_scope(root_dir: Path, database_url: Optional[str] = None) -> Iterator[Session]:
    """Provides a transactional SQLAlchemy session with automatic commit/rollback."""
    url = database_url or resolve_database_url(root_dir)
    get_engine(root_dir, database_url=url)
    factory = _SESSION_FACTORIES[url]
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
