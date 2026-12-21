"""AG-T032 evidence: crash/retry idempotency test (plus the transactional
outbox write and worker-consumption behavior the idempotency test depends
on).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.gateway_events.models import (
    MAX_OUTBOX_ATTEMPTS,
    OUTBOX_STATUS_DEAD_LETTER,
    OUTBOX_STATUS_PENDING,
    OUTBOX_STATUS_PUBLISHED,
    GatewayEventRecord,
    OutboxEntry,
)
from app.services import gateway_events_service as svc

ORG = uuid.uuid4()
OTHER_ORG = uuid.uuid4()


def _scope(org: uuid.UUID = ORG) -> OrganizationScope:
    return OrganizationScope(OrganizationContext(org))


def _record_kwargs(**overrides: object) -> dict[str, Any]:
    base: dict[str, Any] = {
        "correlation_id": "corr-1",
        "session_id": "sess-1",
        "action_id": "act-1",
        "event_type": "prompt",
        "payload": {"text": "hello"},
    }
    base.update(overrides)
    return base


# --- authoritative write + transactional outbox ---


def test_record_gateway_event_creates_both_rows_in_one_call(sqlite_session: Session) -> None:
    scope = _scope()

    record, outbox_entry, created = svc.record_gateway_event(
        sqlite_session, scope, **_record_kwargs()
    )

    assert created is True
    assert record.correlation_id == "corr-1"
    assert record.payload == {"text": "hello"}
    assert outbox_entry.gateway_event_id == record.id
    assert outbox_entry.status == OUTBOX_STATUS_PENDING
    assert outbox_entry.attempt_count == 0


def test_the_outbox_entry_exists_before_any_explicit_commit(sqlite_session: Session) -> None:
    """The 'transactional' half: both rows land in the same flush/transaction
    - the outbox row is queryable immediately, without a separate commit
    step, proving it isn't written by some later, independent operation
    that could fail or be skipped."""
    scope = _scope()
    record, _, _ = svc.record_gateway_event(sqlite_session, scope, **_record_kwargs())

    rows = (
        sqlite_session.execute(select(OutboxEntry).where(OutboxEntry.gateway_event_id == record.id))
        .scalars()
        .all()
    )
    assert len(rows) == 1


# --- idempotency: the core AG-T032 evidence ---


def test_recording_the_same_natural_key_twice_returns_the_existing_row(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    first_record, first_outbox, first_created = svc.record_gateway_event(
        sqlite_session, scope, **_record_kwargs()
    )
    sqlite_session.commit()

    second_record, second_outbox, second_created = svc.record_gateway_event(
        sqlite_session, scope, **_record_kwargs()
    )
    sqlite_session.commit()

    assert first_created is True
    assert second_created is False
    assert second_record.id == first_record.id
    assert second_outbox.id == first_outbox.id

    all_records = sqlite_session.execute(select(GatewayEventRecord)).scalars().all()
    assert len(all_records) == 1
    all_outbox_entries = sqlite_session.execute(select(OutboxEntry)).scalars().all()
    assert len(all_outbox_entries) == 1


def test_retrying_after_a_simulated_crash_before_commit_does_not_duplicate(
    sqlite_session: Session,
) -> None:
    """Simulates the exact AG-T032 scenario: a first attempt writes (flushes)
    the event but the process crashes before the transaction commits (here,
    an explicit rollback stands in for the crash - a rolled-back transaction
    never happened as far as the database is concerned). The retry that
    follows must succeed and create exactly one row, not be blocked by a
    half-written attempt and not create a duplicate once it does succeed.
    """
    scope = _scope()

    svc.record_gateway_event(sqlite_session, scope, **_record_kwargs())
    sqlite_session.rollback()  # the "crash": the first attempt never committed

    record, outbox_entry, created = svc.record_gateway_event(
        sqlite_session, scope, **_record_kwargs()
    )
    sqlite_session.commit()

    assert created is True
    all_records = sqlite_session.execute(select(GatewayEventRecord)).scalars().all()
    assert len(all_records) == 1
    assert all_records[0].id == record.id


def test_retrying_after_a_successful_commit_is_a_no_op_not_a_duplicate(
    sqlite_session: Session,
) -> None:
    """The other half of crash/retry idempotency: the first attempt *did*
    commit (the crash happened after the DB ack but before the caller
    learned about it - e.g. the response never reached the client), so the
    client retries anyway. The retry must recognize the event already
    exists rather than creating a second authoritative record for it."""
    scope = _scope()
    svc.record_gateway_event(sqlite_session, scope, **_record_kwargs())
    sqlite_session.commit()

    for _ in range(3):
        _, _, created = svc.record_gateway_event(sqlite_session, scope, **_record_kwargs())
        sqlite_session.commit()
        assert created is False

    all_records = sqlite_session.execute(select(GatewayEventRecord)).scalars().all()
    assert len(all_records) == 1


def test_a_different_action_id_is_a_distinct_event_not_a_retry(sqlite_session: Session) -> None:
    scope = _scope()
    svc.record_gateway_event(sqlite_session, scope, **_record_kwargs(action_id="act-1"))
    svc.record_gateway_event(sqlite_session, scope, **_record_kwargs(action_id="act-2"))
    sqlite_session.commit()

    all_records = sqlite_session.execute(select(GatewayEventRecord)).scalars().all()
    assert len(all_records) == 2


def test_events_are_organization_scoped_not_globally_deduplicated(
    sqlite_session: Session,
) -> None:
    """The same correlation_id/action_id/event_type from two different
    organizations must never collide - organization scoping (ADR-0004) is
    structural here the same as everywhere else."""
    svc.record_gateway_event(sqlite_session, _scope(ORG), **_record_kwargs())
    svc.record_gateway_event(sqlite_session, _scope(OTHER_ORG), **_record_kwargs())
    sqlite_session.commit()

    all_records = sqlite_session.execute(select(GatewayEventRecord)).scalars().all()
    assert len(all_records) == 2


def test_outbox_invariant_error_when_a_record_has_no_outbox_entry(
    sqlite_session: Session,
) -> None:
    """Defense-in-depth: if the "one outbox row per event, same
    transaction" invariant is ever violated (e.g. by a bug bypassing
    `record_gateway_event`), the service must raise loudly rather than
    silently treating the event as never having been queued."""
    scope = _scope()
    from app.repositories.gateway_events_repository import GatewayEventRepository

    GatewayEventRepository(sqlite_session, scope).add(
        GatewayEventRecord(
            correlation_id="orphan",
            session_id="s",
            action_id="a",
            event_type="prompt",
            payload={},
        )
    )
    sqlite_session.commit()

    with pytest.raises(svc.GatewayEventOutboxInvariantError):
        svc.record_gateway_event(
            sqlite_session, scope, **_record_kwargs(correlation_id="orphan", action_id="a")
        )


# --- worker consumption: claim / publish / process ---


def test_claim_outbox_batch_returns_only_pending_due_entries(sqlite_session: Session) -> None:
    scope = _scope()
    svc.record_gateway_event(sqlite_session, scope, **_record_kwargs(action_id="a1"))
    svc.record_gateway_event(sqlite_session, scope, **_record_kwargs(action_id="a2"))
    sqlite_session.commit()

    claimed = svc.claim_outbox_batch(sqlite_session, scope, batch_size=10)

    assert len(claimed) == 2
    assert {entry.status for entry in claimed} == {OUTBOX_STATUS_PENDING}


def test_claim_outbox_batch_respects_batch_size(sqlite_session: Session) -> None:
    scope = _scope()
    for i in range(5):
        svc.record_gateway_event(sqlite_session, scope, **_record_kwargs(action_id=f"a{i}"))
    sqlite_session.commit()

    claimed = svc.claim_outbox_batch(sqlite_session, scope, batch_size=2)

    assert len(claimed) == 2


def test_claim_outbox_batch_skips_entries_not_yet_available(sqlite_session: Session) -> None:
    scope = _scope()
    _, outbox_entry, _ = svc.record_gateway_event(sqlite_session, scope, **_record_kwargs())
    outbox_entry.available_at = datetime.now(UTC) + timedelta(hours=1)
    sqlite_session.commit()

    claimed = svc.claim_outbox_batch(sqlite_session, scope, batch_size=10)

    assert claimed == []


def test_claim_outbox_batch_is_organization_scoped(sqlite_session: Session) -> None:
    svc.record_gateway_event(sqlite_session, _scope(ORG), **_record_kwargs())
    sqlite_session.commit()

    claimed = svc.claim_outbox_batch(sqlite_session, _scope(OTHER_ORG), batch_size=10)

    assert claimed == []


def test_publish_outbox_entry_marks_success_and_records_published_at(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    record, outbox_entry, _ = svc.record_gateway_event(sqlite_session, scope, **_record_kwargs())
    sqlite_session.commit()

    received: list[tuple[GatewayEventRecord, OutboxEntry]] = []
    result = svc.publish_outbox_entry(
        sqlite_session, scope, outbox_entry, publisher=lambda e, o: received.append((e, o))
    )

    assert result.status == OUTBOX_STATUS_PUBLISHED
    assert result.published_at is not None
    assert received == [(record, outbox_entry)]


def test_publish_outbox_entry_backs_off_and_stays_pending_on_transient_failure(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    _, outbox_entry, _ = svc.record_gateway_event(sqlite_session, scope, **_record_kwargs())
    sqlite_session.commit()

    def _fail(event: GatewayEventRecord, entry: OutboxEntry) -> None:
        raise RuntimeError("downstream unavailable")

    # Compared against a fresh wall-clock reference (rather than the
    # entry's own pre-publish `available_at`) so this isn't sensitive to
    # whether SQLite's round trip preserves tzinfo on a reloaded attribute -
    # only the *effect* of backing off into the future matters here.
    before = datetime.now(UTC)
    result = svc.publish_outbox_entry(sqlite_session, scope, outbox_entry, publisher=_fail)

    assert result.status == OUTBOX_STATUS_PENDING
    assert result.attempt_count == 1
    assert result.last_error is not None and "downstream unavailable" in result.last_error
    assert result.available_at > before


def test_publish_outbox_entry_dead_letters_after_max_attempts(sqlite_session: Session) -> None:
    scope = _scope()
    _, outbox_entry, _ = svc.record_gateway_event(sqlite_session, scope, **_record_kwargs())
    sqlite_session.commit()

    def _fail(event: GatewayEventRecord, entry: OutboxEntry) -> None:
        raise RuntimeError("permanent failure")

    result = outbox_entry
    for _ in range(MAX_OUTBOX_ATTEMPTS):
        result = svc.publish_outbox_entry(sqlite_session, scope, result, publisher=_fail)

    assert result.attempt_count == MAX_OUTBOX_ATTEMPTS
    assert result.status == OUTBOX_STATUS_DEAD_LETTER


def test_process_outbox_batch_claims_and_publishes_in_one_call(sqlite_session: Session) -> None:
    """Exercises the full worker-consumption loop end to end: this is the
    shape a worker's poll tick calls once per iteration."""
    scope = _scope()
    svc.record_gateway_event(sqlite_session, scope, **_record_kwargs(action_id="a1"))
    svc.record_gateway_event(sqlite_session, scope, **_record_kwargs(action_id="a2"))
    sqlite_session.commit()

    consumed_action_ids: list[str] = []

    def _consume(event: GatewayEventRecord, entry: OutboxEntry) -> None:
        consumed_action_ids.append(event.action_id)

    results = svc.process_outbox_batch(sqlite_session, scope, batch_size=10, publisher=_consume)
    sqlite_session.commit()

    assert sorted(consumed_action_ids) == ["a1", "a2"]
    assert all(entry.status == OUTBOX_STATUS_PUBLISHED for entry in results)

    # A second tick finds nothing left to do - published entries are never
    # re-claimed.
    second_pass = svc.process_outbox_batch(sqlite_session, scope, batch_size=10, publisher=_consume)
    assert second_pass == []
