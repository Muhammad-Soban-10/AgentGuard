"""AG-T084 evidence: the Alembic revision history and a live service-layer
round trip against a real, running PostgreSQL 16 - the actual production
target (ADR-0004) - rather than `test_migrations.py`'s throwaway SQLite
database. SQLite is deliberately sufficient for that file's own purpose
(every model uses only dialect-portable types, precisely so schema shape
is exercisable there without a real Postgres); this file instead proves
two things SQLite cannot: that the migration history applies cleanly to
Postgres itself (index/constraint syntax, `Uuid`/`JSON`/`DateTime(timezone=
True)` actually round-tripping through psycopg, not just SQLAlchemy's
SQLite dialect shim), and that a real service (`policy_admin_service`,
AG-T081) reads and writes correctly through a real `psycopg` connection
afterward.

Requires a Postgres reachable at `AGENTGUARD_TEST_POSTGRES_URL` (default
`postgresql+psycopg://agentguard:agentguard@localhost:5432/agentguard`,
matching `docker-compose.yml`'s `postgres` service) with `CREATEDB` on that
role - what CI's `integration-profile` job starts before running this
file. Skips with a clear message, rather than failing, when unreachable,
the same posture `test_keycloak_oidc.py`/`test_object_storage_real_server.
py` already take for their own optional real-service dependencies. Creates
and drops its own throwaway database per test run rather than touching
whatever the reachable server's default database already holds.
"""

from __future__ import annotations

import os
import sys
import uuid
from collections.abc import Generator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND_ROOT))
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

from app.core.org_scope import OrganizationContext, OrganizationScope  # noqa: E402
from app.services.policy_admin_service import (  # noqa: E402
    activate_policy_version,
    evaluate_active_policy,
    import_policy_version,
)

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
    not _postgres_reachable(),
    reason=(
        f"no Postgres reachable at {_MAINT_URL} - run `docker compose up -d postgres` "
        "or set AGENTGUARD_TEST_POSTGRES_URL to point at one (its role needs CREATEDB)"
    ),
)


@pytest.fixture
def throwaway_postgres_db() -> Generator[str, None, None]:
    """Creates `agentguard_it_<random>` on the reachable server, yields its
    SQLAlchemy URL, and drops it afterward - real Postgres, but never the
    server's own persistent database."""
    db_name = f"agentguard_it_{uuid.uuid4().hex[:12]}"
    maint_dsn = _psycopg_dsn(_MAINT_URL)

    with psycopg.connect(maint_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{db_name}"')  # noqa: S608 - not user input

    base = _MAINT_URL.rsplit("/", 1)[0]
    db_url = f"{base}/{db_name}"
    try:
        yield db_url
    finally:
        with psycopg.connect(maint_dsn, autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (db_name,),
            )
            conn.execute(f'DROP DATABASE IF EXISTS "{db_name}"')  # noqa: S608 - not user input


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_the_full_migration_history_upgrades_and_downgrades_cleanly_on_real_postgres(
    throwaway_postgres_db: str,
) -> None:
    cfg = _alembic_config(throwaway_postgres_db)

    command.upgrade(cfg, "head")
    engine = create_engine(throwaway_postgres_db)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert {"organizations", "policy_versions", "notification_delivery_records"}.issubset(tables)

    command.downgrade(cfg, "base")
    engine = create_engine(throwaway_postgres_db)
    tables_after_downgrade = set(inspect(engine).get_table_names()) - {"alembic_version"}
    engine.dispose()
    assert tables_after_downgrade == set()

    # Re-upgrading after a full downgrade must also succeed cleanly - the
    # same "downgrade isn't a one-way trapdoor" guarantee test_migrations.py
    # already proves on SQLite, now proved against real Postgres syntax.
    command.upgrade(cfg, "head")


def test_policy_admin_service_round_trips_through_a_real_postgres_connection(
    throwaway_postgres_db: str,
) -> None:
    """A real service (not a hand-rolled query) writing to and reading
    from real Postgres - the same publish/evaluate flow `test_policy_admin_
    service.py` already proves against SQLite, now proved against the
    actual production database engine."""
    command.upgrade(_alembic_config(throwaway_postgres_db), "head")
    engine = create_engine(throwaway_postgres_db)
    try:
        with Session(engine) as session:
            scope = OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))
            content = {
                "policy_id": "pg-integration-policy",
                "version": 1,
                "default_decision": "allow",
                "rules": [
                    {
                        "name": "block-writes",
                        "when": {"side_effect_class": "write"},
                        "decision": "block",
                    }
                ],
            }

            version = import_policy_version(
                session,
                scope,
                policy_id="pg-integration-policy",
                content=content,
                source="integration-test",
                created_by="tester",
            )
            activated = activate_policy_version(
                session, scope, policy_id="pg-integration-policy", version=version.version
            )
            assert activated.status == "active"

            result = evaluate_active_policy(
                session,
                scope,
                policy_id="pg-integration-policy",
                facts={"side_effect_class": "write"},
            )
            assert result.decision.value == "block"
    finally:
        engine.dispose()
