"""AG-T034 evidence: restart test ("prove process restart does not corrupt
authoritative traces").

Exercises AG-T032's authoritative `GatewayEventRecord`/`OutboxEntry` tables
across a simulated process restart: a file-backed SQLite database (not
`:memory:`, specifically so data survives disposing and recreating the
engine - the same portability approach AG-T008's `test_migrations.py`
already established for this repo) stands in for "the database survives
even though the process talking to it does not." A real PostgreSQL 16
instance was additionally used for interactive, manual verification of this
exact scenario in this session (see AG-T032's evidence and
`docs/evidence/AG-T034-gateway-benchmark-report.md`); this test is the
portable, CI-runnable version of the same guarantee.
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

# `backend/` is a separate deployable service (ADR-0002) with its own
# requirements.txt/CI leg and is not on `sys.path` by default here - add it
# explicitly, the same way `test_observability_trace.py` and
# `database/migrations/env.py` do for the same reason.
REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_ROOT = REPO_ROOT / "backend"
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from app.core.org_scope import OrganizationContext, OrganizationScope  # noqa: E402
from app.domain.gateway_events.models import (  # noqa: E402
    OUTBOX_STATUS_PENDING,
    OUTBOX_STATUS_PUBLISHED,
    GatewayEventRecord,
    OutboxEntry,
)
from app.services import gateway_events_service as svc  # noqa: E402

ALEMBIC_INI = REPO_ROOT / "alembic.ini"
ORG = uuid.uuid4()


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(ORG))


def _migrate(db_url: str) -> None:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def test_a_committed_event_and_outbox_entry_survive_a_process_restart(
    tmp_path: Path,
) -> None:
    """Write the authoritative event + outbox row, "restart the process"
    (dispose the engine entirely, then open a brand new one against the
    same on-disk database), and confirm every field - including the ids
    that tie a trace together - reads back byte-for-byte identical."""
    db_url = f"sqlite:///{tmp_path / 'recovery.db'}"
    _migrate(db_url)

    engine_before = create_engine(db_url, future=True)
    with Session(engine_before, future=True) as session:
        record, outbox_entry, _ = svc.record_gateway_event(
            session,
            _scope(),
            correlation_id="recovery-corr",
            session_id="recovery-session",
            action_id="recovery-action",
            event_type="prompt",
            payload={"text": "does this survive a restart?"},
            trust_zone="user",
        )
        session.commit()
        record_id, outbox_id = record.id, outbox_entry.id
    engine_before.dispose()  # the "process exits"

    # "The process restarts": a completely fresh engine/connection pool
    # against the same database file, sharing no Python state with the one
    # above.
    engine_after = create_engine(db_url, future=True)
    with Session(engine_after, future=True) as session:
        reloaded_record = session.get(GatewayEventRecord, record_id)
        reloaded_outbox = session.get(OutboxEntry, outbox_id)

    assert reloaded_record is not None
    assert reloaded_outbox is not None
    assert reloaded_record.organization_id == ORG
    assert reloaded_record.correlation_id == "recovery-corr"
    assert reloaded_record.session_id == "recovery-session"
    assert reloaded_record.action_id == "recovery-action"
    assert reloaded_record.event_type == "prompt"
    assert reloaded_record.trust_zone == "user"
    assert reloaded_record.payload == {"text": "does this survive a restart?"}
    assert reloaded_outbox.gateway_event_id == reloaded_record.id
    assert reloaded_outbox.status == OUTBOX_STATUS_PENDING
    engine_after.dispose()


def test_a_crash_between_claim_and_publish_leaves_the_entry_safely_reclaimable(
    tmp_path: Path,
) -> None:
    """The trickier restart scenario: a worker process claims an outbox
    entry (in a real Postgres deployment, under `FOR UPDATE SKIP LOCKED`)
    and then crashes before publishing it or committing anything. The next
    worker to start up (a fresh engine/session, simulating the restart)
    must still be able to claim and successfully publish that same entry -
    it must never be permanently stuck, lost, or duplicated by the crash.
    """
    db_url = f"sqlite:///{tmp_path / 'recovery_crash.db'}"
    _migrate(db_url)

    engine = create_engine(db_url, future=True)
    with Session(engine, future=True) as seed_session:
        svc.record_gateway_event(
            seed_session,
            _scope(),
            correlation_id="crash-corr",
            session_id="crash-session",
            action_id="crash-action",
            event_type="prompt",
            payload={"text": "will this get stuck?"},
        )
        seed_session.commit()
    engine.dispose()

    # "Worker process A": claims the entry, then crashes before publishing
    # or committing anything about the claim itself.
    engine_a = create_engine(db_url, future=True)
    with Session(engine_a, future=True) as session_a:
        claimed = svc.claim_outbox_batch(session_a, _scope(), batch_size=10)
        assert len(claimed) == 1
        session_a.close()  # crash: no commit, no publish
    engine_a.dispose()

    # "Worker process B": a fresh restart. The entry must still be pending
    # and claimable - the crash must not have left it stuck or lost.
    engine_b = create_engine(db_url, future=True)
    published_action_ids: list[str] = []
    with Session(engine_b, future=True) as session_b:
        reclaimed = svc.claim_outbox_batch(session_b, _scope(), batch_size=10)
        assert len(reclaimed) == 1
        assert reclaimed[0].status == OUTBOX_STATUS_PENDING

        results = svc.process_outbox_batch(
            session_b,
            _scope(),
            batch_size=10,
            publisher=lambda event, entry: published_action_ids.append(event.action_id),
        )
        session_b.commit()
        result_count = len(results)
        result_status = results[0].status

    assert published_action_ids == ["crash-action"]
    assert result_count == 1
    assert result_status == OUTBOX_STATUS_PUBLISHED
    engine_b.dispose()

    # A third restart confirms the published entry is not re-delivered.
    engine_c = create_engine(db_url, future=True)
    with Session(engine_c, future=True) as session_c:
        remaining = svc.claim_outbox_batch(session_c, _scope(), batch_size=10)
        published_count = len(
            session_c.execute(
                select(OutboxEntry).where(OutboxEntry.status == OUTBOX_STATUS_PUBLISHED)
            )
            .scalars()
            .all()
        )
    assert remaining == []
    assert published_count == 1
    engine_c.dispose()
