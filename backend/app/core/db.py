"""Database engine, session factory, and declarative base (AG-T005).

This wires the engine/session/`Base` that both the FastAPI app and Alembic's
`env.py` share.

The engine is created **lazily**, on first use, rather than at import time.
SQLAlchemy engines do not open a connection when constructed, but
`create_engine()` *does* import the DBAPI driver eagerly - so a module-level
`create_engine(settings.database_url)` made importing `app.core.db` (and
therefore every model, repository, service and test in this package) fail on
any machine without a working `libpq`/`psycopg` binary, even for the unit
tests that use their own in-memory SQLite engine and never touch Postgres at
all. `get_engine()` defers that driver import to the first caller that
actually needs a real database connection.
"""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    """Shared declarative base for every ORM model in the service."""


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """The process-wide SQLAlchemy engine, created on first use."""
    global _engine
    if _engine is None:
        _engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """The process-wide session factory, bound to `get_engine()`."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(), autoflush=False, autocommit=False, future=True
        )
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding one request-scoped session, closed after
    use.

    Commits on a successful request and rolls back on any exception -
    without the commit, `repository.add()`/`.save()`'s `session.flush()`
    sends writes to the database within the request's transaction but never
    finalizes it, so `db.close()` at the end of the request would silently
    discard them (a flushed-but-uncommitted transaction is rolled back on
    close, per SQLAlchemy's session lifecycle) - every route would appear to
    succeed (a real row id, a 200/201 response) while persisting nothing
    across requests against a real database. Only masked in tests because
    `backend/tests/*_api.py`'s `get_db` override reuses one `sqlite_session`
    across every request in a test without ever closing it, so later
    requests/assertions see earlier ones' *flushed* (not committed) rows
    within that same still-open session - never exercising this real
    per-request commit/rollback path at all. On any exception, rolls back
    first - a session left in a failed transaction state (e.g. after a
    `sqlalchemy.exc.IntegrityError`) raises on every subsequent operation
    until rolled back, which would otherwise only surface on the *next*
    unrelated request to reuse a pooled connection.
    """
    db = get_session_factory()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
