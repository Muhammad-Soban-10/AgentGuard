"""AG-T086 evidence: organization-isolation negative tests against a real,
running PostgreSQL 16 (ADR-0004's actual production target), covering
surfaces beyond the single `Workspace` table `backend/tests/
test_repository_isolation.py` already proves isolation for on SQLite.

Cache-key isolation (`backend/tests/test_cache.py`, real throwaway
`redis-server`) and object-storage-path isolation
(`tests/integration/test_object_storage_real_server.py`, a real S3-protocol
HTTP server) are already covered by real, non-mocked services elsewhere and
are not repeated here - this file's job is the surfaces that were still
only proved on SQLite (registry/approval/notification repositories) plus
one surface that *cannot* be meaningfully proved on SQLite at all: the
outbox's `SELECT ... FOR UPDATE SKIP LOCKED` claim, whose own docstring
(`OutboxEntryRepository.claim_pending_batch`) says its concurrent-
multi-worker guarantee "is only exercised - deliberately - against real
Postgres, not SQLite." The last test here is that exercise, and doubles as
AG-T088 fault-injection evidence: it proves that two workers racing to
claim-and-publish the same organization's pending events (via
`process_outbox_batch`) never both publish the same event - no duplicate
downstream publication of one authoritative `GatewayEventRecord` - and
that publication never crosses an organization boundary even under real
concurrent load.

Requires a Postgres reachable at `AGENTGUARD_TEST_POSTGRES_URL` (same
default and skip posture as `test_postgres_integration.py`).
"""

from __future__ import annotations

import os
import sys
import threading
import uuid
from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND_ROOT))
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

from app.core.org_scope import OrganizationContext, OrganizationScope  # noqa: E402
from app.domain.approval.models import ApprovalRequest  # noqa: E402
from app.domain.gateway_events.models import GatewayEventRecord, OutboxEntry  # noqa: E402
from app.domain.notifications.models import NotificationDeliveryRecord  # noqa: E402
from app.domain.registry.models import AISystem  # noqa: E402
from app.repositories.approval_repository import ApprovalRequestRepository  # noqa: E402
from app.repositories.notification_repository import NotificationDeliveryRepository  # noqa: E402
from app.repositories.registry_repository import AISystemRepository  # noqa: E402
from app.services.gateway_events_service import (  # noqa: E402
    Publisher,
    process_outbox_batch,
    record_gateway_event,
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
def isolation_db_url() -> Generator[str, None, None]:
    """Creates a throwaway database, migrates it to head once, and yields
    its URL - every test in this file shares one migrated database (each
    test uses its own fresh `organization_id`s, so no cross-test
    interference is possible) rather than re-running the full migration
    history per test."""
    db_name = f"agentguard_isolation_{uuid.uuid4().hex[:12]}"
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


def _scope(org_id: uuid.UUID) -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=org_id))


def test_registry_entries_and_their_unique_name_constraint_are_isolated_on_real_postgres(
    isolation_db_url: str,
) -> None:
    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    engine = create_engine(isolation_db_url)
    try:
        with Session(engine) as session:
            repo_a = AISystemRepository(session, _scope(org_a))
            repo_b = AISystemRepository(session, _scope(org_b))

            created_a = repo_a.add(
                AISystem(
                    name="Support Copilot",
                    purpose="Answer tickets",
                    environment="production",
                    owner="team-a@example.test",
                )
            )
            # The exact same `name` in a different organization must not
            # collide with `uq_ai_system_org_name` - the constraint is
            # scoped to (organization_id, name), not to name alone.
            created_b = repo_b.add(
                AISystem(
                    name="Support Copilot",
                    purpose="Different team's copilot",
                    environment="production",
                    owner="team-b@example.test",
                )
            )
            session.commit()

            assert repo_a.get(created_b.id) is None
            assert repo_b.get(created_a.id) is None
            assert [row.id for row in repo_a.list_all()] == [created_a.id]
            assert [row.id for row in repo_b.list_all()] == [created_b.id]
    finally:
        engine.dispose()


def test_approval_requests_are_isolated_on_real_postgres(isolation_db_url: str) -> None:
    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    engine = create_engine(isolation_db_url)
    try:
        with Session(engine) as session:
            repo_a = ApprovalRequestRepository(session, _scope(org_a))
            repo_b = ApprovalRequestRepository(session, _scope(org_b))

            created_a = repo_a.add(
                ApprovalRequest(
                    tool_registry_entry_id=uuid.uuid4(),
                    correlation_id="corr-a-1",
                    target="tool:delete_record",
                    arguments_digest="a" * 64,
                    requested_by="agent-a",
                    risk_summary={"side_effect_class": "destructive"},
                )
            )
            session.commit()

            assert repo_b.get(created_a.id) is None
            assert repo_b.list_all() == []
            assert [row.id for row in repo_a.list_all()] == [created_a.id]
    finally:
        engine.dispose()


def test_notification_delivery_records_are_isolated_on_real_postgres(isolation_db_url: str) -> None:
    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    engine = create_engine(isolation_db_url)
    try:
        with Session(engine) as session:
            repo_a = NotificationDeliveryRepository(session, _scope(org_a))
            repo_b = NotificationDeliveryRepository(session, _scope(org_b))

            created_a = repo_a.add(
                NotificationDeliveryRecord(
                    event_type="finding_created",
                    reference_type="finding",
                    reference_id=uuid.uuid4(),
                    channel="email",
                    subject="New finding",
                    body="A new finding was recorded.",
                )
            )
            session.commit()

            assert repo_b.get(created_a.id) is None
            assert repo_b.list_all() == []
    finally:
        engine.dispose()


def _record_pending_events(
    engine: object, *, organization_id: uuid.UUID, count: int, prefix: str
) -> None:
    with Session(engine) as session:  # type: ignore[arg-type]
        scope = _scope(organization_id)
        for i in range(count):
            record_gateway_event(
                session,
                scope,
                correlation_id=f"{prefix}-corr-{i}",
                session_id=f"{prefix}-session",
                action_id=f"{prefix}-action-{i}",
                event_type="tool_call",
                payload={"tool": "noop"},
            )
        session.commit()


def test_concurrent_outbox_workers_across_orgs_never_cross_leak_or_double_publish_on_real_postgres(
    isolation_db_url: str,
) -> None:
    """The fault-injection scenario this proves: two worker instances
    (AG-T088's "duplicate messages" / concurrent consumers) polling and
    publishing the outbox for the *same* organization at the *same* time
    must never both walk away having published the same entry - that would
    mean one gateway event gets acted on twice, exactly the "duplicate
    authoritative action" the task asks to rule out.

    This deliberately drives `process_outbox_batch` (claim + publish +
    mark-published, one call, one transaction) rather than
    `claim_outbox_batch` alone: a bare `SELECT ... FOR UPDATE SKIP LOCKED`
    only excludes a *concurrently open* transaction from a row - it does
    not, by itself, stop a *later, separate* transaction from re-selecting
    the same still-`pending` row, because nothing has marked it non-pending
    yet. `process_outbox_batch` is what a real worker tick actually calls
    (see its own docstring), and it is only the `publish_outbox_entry`
    half - executed inside the *same* transaction as the claim, before
    either thread's commit - that turns "briefly locked" into "durably no
    longer available." That is the actual mechanism this test needs to
    exercise for "no duplicate authoritative action" to mean anything.

    Threads (not asyncio tasks) are used deliberately so the two workers'
    transactions genuinely overlap in wall-clock time against the real
    database, each on its own connection/session - the only way to
    actually exercise Postgres row locking rather than Python-level
    concurrency.
    """
    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    engine = create_engine(isolation_db_url, pool_size=8, max_overflow=8)
    try:
        _ENTRIES_PER_ORG = 20
        _record_pending_events(
            engine, organization_id=org_a, count=_ENTRIES_PER_ORG, prefix="org-a"
        )
        _record_pending_events(
            engine, organization_id=org_b, count=_ENTRIES_PER_ORG, prefix="org-b"
        )

        published_lock = threading.Lock()
        published: list[tuple[str, uuid.UUID]] = []  # (worker_label, gateway_event_id)

        def _publisher_for(label: str) -> Publisher:
            def _publish(record: GatewayEventRecord, _entry: OutboxEntry) -> None:
                with published_lock:
                    published.append((label, record.id))

            return _publish

        start_barrier = threading.Barrier(4)

        def _worker(label: str, organization_id: uuid.UUID) -> None:
            start_barrier.wait(timeout=5)
            with Session(engine) as session:
                process_outbox_batch(
                    session,
                    _scope(organization_id),
                    batch_size=_ENTRIES_PER_ORG,
                    publisher=_publisher_for(label),
                    now=datetime.now(UTC),
                )
                session.commit()

        threads = [
            threading.Thread(target=_worker, args=("a1", org_a)),
            threading.Thread(target=_worker, args=("a2", org_a)),
            threading.Thread(target=_worker, args=("b1", org_b)),
            threading.Thread(target=_worker, args=("b2", org_b)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        published_a_ids = [event_id for label, event_id in published if label.startswith("a")]
        published_b_ids = [event_id for label, event_id in published if label.startswith("b")]

        # No cross-organization leakage: org A's two racing workers never
        # publish any of org B's events, and vice versa.
        assert set(published_a_ids).isdisjoint(published_b_ids)

        # No duplicate authoritative publication: between the two racing
        # same-organization workers, every one of that organization's 20
        # pending events was published exactly once in total across
        # *both* workers - not zero (lost under the race) and not twice
        # (published by both).
        assert len(published_a_ids) == _ENTRIES_PER_ORG
        assert len(published_b_ids) == _ENTRIES_PER_ORG
        assert len(set(published_a_ids)) == _ENTRIES_PER_ORG, "org A had a duplicate publish"
        assert len(set(published_b_ids)) == _ENTRIES_PER_ORG, "org B had a duplicate publish"

        # Every entry went to exactly one worker, not a "some to each,
        # re-published by the other" split that would still net out to the
        # right count while actually double-processing a subset.
        publishers_per_event: dict[uuid.UUID, set[str]] = {}
        for label, event_id in published:
            publishers_per_event.setdefault(event_id, set()).add(label)
        assert all(len(labels) == 1 for labels in publishers_per_event.values())
    finally:
        engine.dispose()
