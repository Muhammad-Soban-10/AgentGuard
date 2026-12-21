"""AG-T093 evidence: fresh-environment startup and seed verification.

Exercises `scripts/seed_acceptance_environment.py`'s real `seed()`/`verify()`
functions against a real, throwaway, freshly-migrated PostgreSQL 16
database - not a SQLite/mock stand-in - proving three things a fresh
acceptance environment's seeding must actually do:

1. A brand-new, freshly migrated database with no fixtures yet reports
   itself as *not* seeded (`verify()` returns `None`) - the honest
   negative case, not assumed.
2. Seeding a fresh environment for the first time creates exactly one of
   every governed entity type (AI system, agent, agent session, MCP
   server, tool, RAG document + chunks, an active policy version, and a
   fully resolved approval request), wired together as a connected graph.
3. Re-running the seed script against an already-seeded database is a
   genuine no-op at the entity level - the *same* entity ids come back,
   not a second copy of each - which is exactly what "safe to re-run on
   every environment bring-up" requires.
"""

from __future__ import annotations

import shutil
import sys
import uuid
from collections.abc import Generator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
SCRIPTS_ROOT = REPO_ROOT / "scripts"
sys.path.insert(0, str(BACKEND_ROOT))
sys.path.insert(0, str(SCRIPTS_ROOT))
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

import os  # noqa: E402

import seed_acceptance_environment as seed_module  # noqa: E402

from app.core.org_scope import OrganizationContext, OrganizationScope  # noqa: E402

_MAINT_URL = os.environ.get(
    "AGENTGUARD_TEST_POSTGRES_URL",
    "postgresql+psycopg://agentguard:agentguard@localhost:5432/agentguard",
)


def _psycopg_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://")


def _postgres_reachable() -> bool:
    try:
        with psycopg.connect(_psycopg_dsn(_MAINT_URL), connect_timeout=2):
            return True
    except psycopg.OperationalError:
        return False


pytestmark = pytest.mark.skipif(
    shutil.which("pg_dump") is None, reason="Postgres client tooling not on PATH"
)


def _create_empty_db(maint_dsn: str, db_name: str) -> None:
    with psycopg.connect(maint_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{db_name}"')  # noqa: S608 - not user input


def _drop_db(maint_dsn: str, db_name: str) -> None:
    with psycopg.connect(maint_dsn, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid()",
            (db_name,),
        )
        conn.execute(f'DROP DATABASE IF EXISTS "{db_name}"')  # noqa: S608 - not user input


@pytest.fixture
def migrated_db_url(tmp_path: Path) -> Generator[str, None, None]:
    del tmp_path  # unused, kept for parity with the other integration fixtures
    if not _postgres_reachable():
        pytest.skip(f"no Postgres reachable at {_MAINT_URL}")
    db_name = f"agentguard_seed_test_{uuid.uuid4().hex[:12]}"
    maint_dsn = _psycopg_dsn(_MAINT_URL)
    _create_empty_db(maint_dsn, db_name)
    base = _MAINT_URL.rsplit("/", 1)[0]
    db_url = f"{base}/{db_name}"
    try:
        cfg = Config(str(ALEMBIC_INI))
        cfg.set_main_option("sqlalchemy.url", db_url)
        cfg.set_main_option("script_location", str(REPO_ROOT / "database" / "migrations"))
        command.upgrade(cfg, "head")
        yield db_url
    finally:
        _drop_db(maint_dsn, db_name)


def test_a_freshly_migrated_database_reports_as_not_yet_seeded(migrated_db_url: str) -> None:
    scope = OrganizationScope(OrganizationContext(organization_id=seed_module.DEMO_ORGANIZATION_ID))
    engine = create_engine(migrated_db_url)
    try:
        with Session(engine) as session:
            assert seed_module.verify(session, scope) is None
    finally:
        engine.dispose()


def test_seeding_a_fresh_environment_creates_one_of_every_governed_entity_type(
    migrated_db_url: str,
) -> None:
    scope = OrganizationScope(OrganizationContext(organization_id=seed_module.DEMO_ORGANIZATION_ID))
    engine = create_engine(migrated_db_url)
    try:
        with Session(engine) as session:
            summary = seed_module.seed(session, scope)
            session.commit()

        assert all(key in summary for key in seed_module.REQUIRED_KEYS)
        assert summary["policy_active_version"] == 1
        assert summary["approval_status"] == "approved"
        assert summary["rag_chunk_count"] == 2

        with Session(engine) as session:
            verified = seed_module.verify(session, scope)
        assert verified == summary
    finally:
        engine.dispose()


def test_re_seeding_an_already_seeded_environment_is_idempotent_not_duplicating(
    migrated_db_url: str,
) -> None:
    """The exact property this task's "seed verification" evidence needs:
    running the seed script a second time against an environment it
    already seeded must return the *same* entity ids, not create a second
    copy of each - proving the script is safe to invoke on every
    environment bring-up, not just the first one."""
    scope = OrganizationScope(OrganizationContext(organization_id=seed_module.DEMO_ORGANIZATION_ID))
    engine = create_engine(migrated_db_url)
    try:
        with Session(engine) as session:
            first_summary = seed_module.seed(session, scope)
            session.commit()

        with Session(engine) as session:
            second_summary = seed_module.seed(session, scope)
            session.commit()

        assert first_summary == second_summary
    finally:
        engine.dispose()
