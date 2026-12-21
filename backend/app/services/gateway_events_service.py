"""Publish normalized gateway events through the transactional outbox
(AG-T032; ADR-0002, ADR-0005).

Three operations, matching AG-T032's task text exactly:

- **Authoritative write** (`record_gateway_event`): the single place a
  `GatewayEventRecord` is created. Idempotent on the natural key
  `(organization_id, correlation_id, action_id, event_type)` - calling it
  twice for the same event (a caller retrying after a crash, a network
  timeout that actually succeeded server-side, ...) returns the existing
  row rather than creating a duplicate. This is the "crash/retry
  idempotency" evidence AG-T032 asks for: a retry is always safe.
- **Transactional outbox**: `record_gateway_event` writes the
  `GatewayEventRecord` and its `OutboxEntry` through the *same* SQLAlchemy
  session without committing - the caller commits once (see
  `backend/app/core/db.py::get_db`), so both rows land in one database
  transaction. Either both exist or neither does; there is no window where
  an event was recorded but never queued, or queued without ever having
  been recorded.
- **Worker consumption** (`claim_outbox_batch` / `publish_outbox_entry` /
  `process_outbox_batch`): a worker-side poll/claim/publish loop. Claiming
  uses `SELECT ... FOR UPDATE SKIP LOCKED` on Postgres (see
  `OutboxEntryRepository.claim_pending_batch`) so multiple worker processes
  can safely share one queue. Publish failures follow ADR-0005's retry
  policy - bounded exponential backoff with jitter while `attempt_count` is
  under `MAX_OUTBOX_ATTEMPTS`, then an immediate, terminal `dead_letter`
  transition once it's exceeded - rather than retrying forever or crashing
  the worker loop.
"""

from __future__ import annotations

import random
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.domain.gateway_events.contract import PublishedEvent, build_published_event
from app.domain.gateway_events.models import (
    MAX_OUTBOX_ATTEMPTS,
    OUTBOX_STATUS_DEAD_LETTER,
    OUTBOX_STATUS_PUBLISHED,
    GatewayEventRecord,
    OutboxEntry,
)
from app.repositories.gateway_events_repository import (
    GatewayEventRepository,
    OutboxEntryRepository,
)

# A worker's publish callback: given the authoritative record and its
# outbox entry, do whatever "downstream publication" means (in production,
# enqueue an Arq job per ADR-0005; in tests, a fixture double). Must raise
# on failure - `publish_outbox_entry` treats any exception as a transient
# publish failure, never a silent no-op.
Publisher = Callable[[GatewayEventRecord, OutboxEntry], None]

_BACKOFF_BASE_SECONDS = 2.0
_BACKOFF_MAX_SECONDS = 60.0


class GatewayEventOutboxInvariantError(RuntimeError):
    """Raised when the "every GatewayEventRecord has exactly one
    OutboxEntry, written in the same transaction" invariant is violated -
    e.g. a `GatewayEventRecord` row exists with no corresponding
    `OutboxEntry`. This should be unreachable if every write goes through
    `record_gateway_event`; it is not a normal runtime condition to expect
    or handle gracefully, so it is raised rather than degraded around.
    """


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _backoff_delay(attempt_count: int) -> timedelta:
    """Bounded exponential backoff with jitter (ADR-0005): doubles per
    attempt, capped at `_BACKOFF_MAX_SECONDS`, plus up to 10% jitter so a
    batch of entries that failed together don't all retry in lockstep."""
    base = min(_BACKOFF_BASE_SECONDS * (2**attempt_count), _BACKOFF_MAX_SECONDS)
    jitter = random.uniform(0, base * 0.1)
    return timedelta(seconds=base + jitter)


def record_gateway_event(
    session: Session,
    scope: OrganizationScope,
    *,
    correlation_id: str,
    session_id: str,
    action_id: str,
    event_type: str,
    payload: dict[str, object],
    trust_zone: str | None = None,
) -> tuple[GatewayEventRecord, OutboxEntry, bool]:
    """Authoritatively record one gateway event and queue it in the same
    transaction. Returns `(record, outbox_entry, created)` - `created` is
    `False` when an identical event (by natural key) already existed, so a
    caller can distinguish "this retry was a no-op" from "this created a
    new row" without a second query.

    Does not commit - the caller's own request/job transaction does that
    (see module docstring). A concurrent duplicate insert racing this one
    is expected to surface as a unique-constraint `IntegrityError` from the
    database rather than being silently absorbed here: that failure rolls
    back the *caller's* transaction, and the caller's own retry then finds
    the row via `get_by_natural_key` on its next attempt - idempotency
    across retries, not silent conflict resolution within one.
    """
    event_repo = GatewayEventRepository(session, scope)
    outbox_repo = OutboxEntryRepository(session, scope)

    existing = event_repo.get_by_natural_key(
        correlation_id=correlation_id, action_id=action_id, event_type=event_type
    )
    if existing is not None:
        existing_outbox = outbox_repo.get_by_gateway_event_id(existing.id)
        if existing_outbox is None:
            raise GatewayEventOutboxInvariantError(
                f"GatewayEventRecord {existing.id} has no matching OutboxEntry"
            )
        return existing, existing_outbox, False

    record = event_repo.add(
        GatewayEventRecord(
            correlation_id=correlation_id,
            session_id=session_id,
            action_id=action_id,
            event_type=event_type,
            trust_zone=trust_zone,
            payload=payload,
        )
    )
    outbox_entry = outbox_repo.add(OutboxEntry(gateway_event_id=record.id))
    return record, outbox_entry, True


def claim_outbox_batch(
    session: Session,
    scope: OrganizationScope,
    *,
    batch_size: int = 10,
    now: datetime | None = None,
) -> list[OutboxEntry]:
    """Claim up to `batch_size` pending, due outbox entries for this
    organization - the "poll" half of worker consumption."""
    return OutboxEntryRepository(session, scope).claim_pending_batch(
        batch_size=batch_size, now=now or _utcnow()
    )


def publish_outbox_entry(
    session: Session, scope: OrganizationScope, entry: OutboxEntry, *, publisher: Publisher
) -> OutboxEntry:
    """Publish one claimed entry via `publisher` - the "claim + publish"
    half of worker consumption. On success, marks the entry `published`.
    On failure (any exception from `publisher`), applies ADR-0005's retry
    policy: bounded exponential backoff while under `MAX_OUTBOX_ATTEMPTS`,
    otherwise an immediate transition to `dead_letter` - never left
    `pending` forever, and never retried unboundedly.
    """
    event_repo = GatewayEventRepository(session, scope)
    outbox_repo = OutboxEntryRepository(session, scope)

    event = event_repo.get(entry.gateway_event_id)
    if event is None:
        raise GatewayEventOutboxInvariantError(
            f"OutboxEntry {entry.id} references missing GatewayEventRecord {entry.gateway_event_id}"
        )

    try:
        publisher(event, entry)
    except Exception as exc:  # noqa: BLE001 - any publisher failure is a transient-retry candidate
        entry.attempt_count += 1
        entry.last_error = str(exc)[:500]
        if entry.attempt_count >= MAX_OUTBOX_ATTEMPTS:
            entry.status = OUTBOX_STATUS_DEAD_LETTER
        else:
            entry.available_at = _utcnow() + _backoff_delay(entry.attempt_count)
        return outbox_repo.save(entry)

    entry.status = OUTBOX_STATUS_PUBLISHED
    entry.published_at = _utcnow()
    return outbox_repo.save(entry)


def process_outbox_batch(
    session: Session,
    scope: OrganizationScope,
    *,
    batch_size: int = 10,
    publisher: Publisher,
    now: datetime | None = None,
) -> list[OutboxEntry]:
    """Claim and publish up to `batch_size` due entries in one call - the
    convenience entry point a worker's poll loop calls once per tick."""
    claimed = claim_outbox_batch(session, scope, batch_size=batch_size, now=now)
    return [publish_outbox_entry(session, scope, entry, publisher=publisher) for entry in claimed]


def get_gateway_event(
    session: Session, scope: OrganizationScope, event_id: uuid.UUID
) -> GatewayEventRecord | None:
    return GatewayEventRepository(session, scope).get(event_id)


def to_published_event(record: GatewayEventRecord) -> PublishedEvent:
    """Translate one internal `GatewayEventRecord` into the §5.7 published
    contract.

    This is the single boundary between AgentGuard's internal table shape
    and what downstream consumers are promised. Two consequences worth
    stating: the record's `payload` is summarized, never forwarded (see
    `contract.build_safe_summary`), and the event's identity is the
    record's own id, so re-publishing the same record - which the outbox's
    bounded retry can legitimately do - produces the same `event_id` and is
    therefore de-duplicable by a consumer.
    """
    return build_published_event(
        organization_id=record.organization_id,
        subject_type="gateway_event",
        subject_id=record.id,
        correlation_id=record.correlation_id,
        internal_event_type=record.event_type,
        payload=record.payload,
        occurred_at=record.created_at,
        event_id=record.id,
    )


__all__ = [
    "GatewayEventOutboxInvariantError",
    "Publisher",
    "claim_outbox_batch",
    "get_gateway_event",
    "process_outbox_batch",
    "publish_outbox_entry",
    "record_gateway_event",
    "to_published_event",
]
