"""Regression test for `app.core.db.get_db`'s commit-on-success behavior.

Discovered while manually verifying AG-T021's SDK registration endpoint
against a real local Postgres instance: `get_db()` only ever `flush()`ed
writes (via `repository.add()`/`.save()`) and never `commit()`ted them, so
`db.close()` at the end of a successful request silently rolled the
transaction back - every route appeared to succeed (a real row id, a
200/201 response) while persisting nothing across requests against a real
database. This affected every write endpoint added since AG-T012, not just
AG-T021's.

It went unnoticed because every HTTP-level test in `backend/tests/*_api.py`
overrides `get_db` to reuse one already-open `sqlite_session` across every
request in a test (see e.g. `test_registry_api.py`'s `client` fixture) -
later requests/assertions see earlier ones' *flushed* rows within that same
still-open session, never exercising the real per-request
open-session/commit/close lifecycle at all.

This test drives the REAL `get_db()` generator directly (not a test
override), twice, against a persistent (file-based, not `:memory:`) SQLite
database - proving a write committed by one `get_db()` call is visible to a
second, independent one, the same "does data survive between separate
requests" property a real Postgres deployment needs. No live Postgres is
required, so this runs in CI like every other backend test.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

import app.core.db as db_module
from app.core.db import Base, get_db
from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.registry.enums import Environment
from app.domain.registry.models import AISystem
from app.repositories.registry_repository import AISystemRepository


@pytest.fixture
def file_backed_session_factory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[None, None, None]:
    """Point `app.core.db`'s lazily-built session factory at a fresh on-disk
    SQLite database for one test, so `get_db()` itself (not a test override)
    can be exercised across multiple independent generator invocations while
    still seeing the same underlying data - an in-memory `:memory:` engine
    would not survive across separately-constructed engine connections the
    way this regression needs to prove.

    Patches the module-level `_session_factory` cache rather than a
    `SessionLocal` constant: `get_session_factory()` builds the real factory
    on first use (so importing this package never needs a Postgres driver),
    and pre-seeding that cache is the equivalent seam."""
    db_path = tmp_path / "get_db_commit_test.db"
    engine = create_engine(f"sqlite+pysqlite:///{db_path}", future=True)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    monkeypatch.setattr(db_module, "_session_factory", session_factory)
    yield
    engine.dispose()


def _drive_one_successful_request(session: Session, organization_id: uuid.UUID, name: str) -> None:
    scope = OrganizationScope(OrganizationContext(organization_id))
    AISystemRepository(session, scope).add(
        AISystem(
            name=name,
            purpose="p",
            environment=Environment.PRODUCTION.value,
            owner="a@example.test",
        )
    )


def test_get_db_commits_a_successful_requests_writes(
    file_backed_session_factory: None,
) -> None:
    organization_id = uuid.uuid4()

    # Drive get_db() to completion exactly as FastAPI would for a
    # successful request: advance past `yield db`, then exhaust the
    # generator (its own db.commit()/db.close() runs on that final advance).
    gen = get_db()
    session = next(gen)
    _drive_one_successful_request(session, organization_id, "Persisted System")
    with pytest.raises(StopIteration):
        next(gen)

    # A second, independent get_db() call - a fresh session, as a second
    # real HTTP request would get - must see the first request's write.
    gen2 = get_db()
    session2 = next(gen2)
    try:
        scope = OrganizationScope(OrganizationContext(organization_id))
        found = AISystemRepository(session2, scope).list_all()
        assert [s.name for s in found] == ["Persisted System"]
    finally:
        gen2.close()


def test_get_db_rolls_back_a_failed_requests_writes(file_backed_session_factory: None) -> None:
    organization_id = uuid.uuid4()

    gen = get_db()
    session = next(gen)
    _drive_one_successful_request(session, organization_id, "Should Not Persist")
    # Simulate the endpoint raising, the way FastAPI signals a generator
    # dependency when the route (or another dependency) fails.
    with pytest.raises(RuntimeError):
        gen.throw(RuntimeError("simulated request failure"))

    gen2 = get_db()
    session2 = next(gen2)
    try:
        scope = OrganizationScope(OrganizationContext(organization_id))
        assert AISystemRepository(session2, scope).list_all() == []
    finally:
        gen2.close()
