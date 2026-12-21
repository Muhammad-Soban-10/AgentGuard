"""AG-T088 evidence: fault-injection tests against real services - a
dropped database connection mid-transaction, and an unreachable object
store - proving each fails cleanly (a catchable error, no silent
corruption) and that a clean retry afterward recovers without producing a
duplicate or partial authoritative record.

Two further AG-T088 scenarios live elsewhere rather than being duplicated
here, because they are already the most direct real-service proof of their
own scenario:

- "Kill workers" / "duplicate messages" for the transactional outbox:
  `tests/integration/test_organization_isolation_postgres.py::
  test_concurrent_outbox_workers_across_orgs_never_cross_leak_or_double_publish_on_real_postgres`
  races two real worker instances against real Postgres and proves no
  event is ever published twice.
- "Duplicate messages" for a human-facing authoritative action:
  `backend/tests/test_approval_service.py::
  test_the_same_approver_retrying_the_same_approve_call_never_duplicates_the_decision_record`
  proves a retried approve call never creates a second decision record.

Requires a Postgres reachable at `AGENTGUARD_TEST_POSTGRES_URL` for the
first test (same default/skip posture as the other integration files);
the second test only needs `moto[server]`, already a backend dependency.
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
from botocore.exceptions import EndpointConnectionError
from moto.server import ThreadedMotoServer
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND_ROOT))
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

from app.core.config import settings  # noqa: E402
from app.core.object_storage import OrganizationObjectStore, get_object_store_client  # noqa: E402
from app.core.org_scope import OrganizationContext, OrganizationScope  # noqa: E402
from app.domain.registry.models import AISystem  # noqa: E402
from app.repositories.registry_repository import AISystemRepository  # noqa: E402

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


@pytest.fixture
def fault_injection_db_url() -> Generator[str, None, None]:
    if not _postgres_reachable():
        pytest.skip(
            f"no Postgres reachable at {_MAINT_URL} - run `docker compose up -d postgres` "
            "or set AGENTGUARD_TEST_POSTGRES_URL to point at one (its role needs CREATEDB)"
        )
    db_name = f"agentguard_fault_{uuid.uuid4().hex[:12]}"
    maint_dsn = _psycopg_dsn(_MAINT_URL)

    with psycopg.connect(maint_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{db_name}"')  # noqa: S608 - not user input

    base = _MAINT_URL.rsplit("/", 1)[0]
    db_url = f"{base}/{db_name}"
    try:
        cfg = Config(str(ALEMBIC_INI))
        cfg.set_main_option("sqlalchemy.url", db_url)
        command.upgrade(cfg, "head")
        yield db_url
    finally:
        with psycopg.connect(maint_dsn, autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (db_name,),
            )
            conn.execute(f'DROP DATABASE IF EXISTS "{db_name}"')  # noqa: S608 - not user input


def test_a_connection_killed_mid_transaction_leaves_no_partial_write_and_a_retry_recovers_cleanly(
    fault_injection_db_url: str,
) -> None:
    """Simulates the "network/storage error" fault-injection scenario at
    the database layer: a worker's connection to Postgres is severed
    (`pg_terminate_backend`, the same mechanism a real network partition or
    an OOM-killed backend process would produce) after data has been
    written to the session but *before* it commits. Proves two things a
    real incident would need to be true: the interrupted session's own
    next operation fails loudly rather than silently succeeding or hanging
    forever, and - critically for "no duplicate authoritative actions" -
    the uncommitted write never became visible to any other connection, so
    a clean retry afterward produces exactly one row, not zero (lost) and
    not two (a phantom partial write plus the retry's own row).
    """
    org_id = uuid.uuid4()
    maint_engine = create_engine(fault_injection_db_url)
    victim_engine = create_engine(fault_injection_db_url)
    try:
        with Session(victim_engine) as victim_session:
            victim_pid = victim_session.execute(text("SELECT pg_backend_pid()")).scalar_one()

            repo = AISystemRepository(
                victim_session, OrganizationScope(OrganizationContext(org_id))
            )
            repo.add(
                AISystem(
                    name="Doomed System",
                    purpose="Never should be committed",
                    environment="production",
                    owner="team-a@example.test",
                )
            )
            victim_session.flush()  # sent to Postgres, inside the open (uncommitted) transaction

            # From a *separate* connection, sever the victim's connection -
            # a real network/process failure between "write sent" and
            # "commit acknowledged," the worst possible moment for one.
            with maint_engine.connect() as killer:
                killer.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": victim_pid})
                killer.commit()

            # The interrupted session's own next operation must fail
            # loudly, not hang or silently pretend to succeed.
            with pytest.raises(OperationalError):
                victim_session.execute(text("SELECT 1"))
            victim_session.rollback()

        # No partial write reached the database: a fresh connection sees
        # nothing, because the killed transaction was never committed.
        with Session(create_engine(fault_injection_db_url)) as checker_session:
            after_kill = AISystemRepository(
                checker_session, OrganizationScope(OrganizationContext(org_id))
            ).list_all()
            assert after_kill == [], "the uncommitted write must not have become visible"

        # A clean retry (a new connection, the same logical write) recovers
        # normally and produces exactly one row - the real "recovery
        # without duplicate authoritative actions" proof: the operator's
        # retry is the *only* row that ever lands, not one plus a ghost
        # from the killed attempt.
        with Session(create_engine(fault_injection_db_url)) as retry_session:
            retry_repo = AISystemRepository(
                retry_session, OrganizationScope(OrganizationContext(org_id))
            )
            retry_repo.add(
                AISystem(
                    name="Doomed System",
                    purpose="Retried after the connection was killed",
                    environment="production",
                    owner="team-a@example.test",
                )
            )
            retry_session.commit()

        with Session(create_engine(fault_injection_db_url)) as final_session:
            final_rows = AISystemRepository(
                final_session, OrganizationScope(OrganizationContext(org_id))
            ).list_all()
            assert len(final_rows) == 1
            assert final_rows[0].purpose == "Retried after the connection was killed"
    finally:
        victim_engine.dispose()
        maint_engine.dispose()


def test_an_unreachable_object_store_endpoint_fails_cleanly_rather_than_hanging_or_corrupting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A real S3-protocol server (`ThreadedMotoServer`) is started, bound to
    a real free port, and then stopped before any request is made against
    it - simulating "the object store is unreachable" (a network partition,
    MinIO restarting) exactly as a real connection-refused failure would
    look from AgentGuard's side: the port itself is real (nothing else can
    bind it out from under this test), but nothing is listening on it, so
    the client's TCP connect fails immediately rather than timing out.
    `OrganizationObjectStore.put`, built through the real production
    `get_object_store_client()` factory and pointed at the dead endpoint
    the same way `test_object_storage_real_server.py`'s `real_object_store_
    client` fixture points it at a live one, must raise a clean, specific
    botocore exception rather than hanging or returning a false success.
    """
    server = ThreadedMotoServer(port=0)
    server.start()
    host, port = server.get_host_and_port()
    endpoint = f"http://{host}:{port}"
    server.stop()  # the port is real, but nothing is listening on it anymore

    monkeypatch.setattr(settings, "object_store_endpoint", endpoint)
    monkeypatch.setattr(settings, "object_store_access_key", "test")
    monkeypatch.setattr(settings, "object_store_secret_key", "test")
    client = get_object_store_client()
    store = OrganizationObjectStore(
        client, OrganizationScope(OrganizationContext(uuid.uuid4())), bucket="agentguard-evidence"
    )

    with pytest.raises(EndpointConnectionError):
        store.put("evidence", "e1.json", body=b"should never be written")
