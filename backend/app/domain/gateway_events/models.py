"""Authoritative gateway event storage and the transactional outbox
(AG-T032; ADR-0002, ADR-0004).

ADR-0002 describes the gateway's asynchronous leg as: "asynchronously
persist the full event via the outbox pattern so a slow DB write never
blocks the AI request path." Two tables implement that:

- `GatewayEventRecord` is the **authoritative** row - Postgres is the single
  source of truth for every decision/trace per ADR-0004, and this is that
  record for one normalized gateway event (AG-T023's envelope plus its
  validated per-type payload, AG-T026).
- `OutboxEntry` is the **transactional outbox** - a row written in the
  *same* database transaction as its `GatewayEventRecord`, so "the event
  was recorded" and "the event is queued for downstream publication" are
  never observably out of sync: either both commit, or neither does. A
  worker (AG-T032's "worker consumption" leg,
  `app.services.gateway_events_service.claim_outbox_batch`) later claims
  pending entries and publishes them without ever risking losing or
  duplicating the underlying authoritative record, because that record was
  never conditioned on the outbox write succeeding - it's the other way
  around.

Both share `CommonEntityMixin` (AG-T005) like every other organization-owned
entity, and both use only the dialect-portable `Uuid`/`JSON`/`DateTime`
types `CommonEntityMixin` already established - so, per AG-T008's existing
Alembic/SQLite testing approach, this module's migration and unit tests run
unchanged against SQLite locally/in CI and against real Postgres in
dev/prod.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Integer, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.models import CommonEntityMixin

# Outbox entry lifecycle. `pending` -> `published` on success; `pending` ->
# `pending` (with `attempt_count` incremented) on a transient publish
# failure; `pending` -> `dead_letter` once `attempt_count` reaches
# `MAX_OUTBOX_ATTEMPTS` (ADR-0005's "permanent -> immediate dead-letter with
# safe error code" retry policy, applied here to outbox publication).
OUTBOX_STATUS_PENDING = "pending"
OUTBOX_STATUS_PUBLISHED = "published"
OUTBOX_STATUS_DEAD_LETTER = "dead_letter"

MAX_OUTBOX_ATTEMPTS = 5


def _utcnow() -> datetime:
    return datetime.now(UTC)


class GatewayEventRecord(CommonEntityMixin, Base):
    """The authoritative, persisted record of one normalized gateway event.

    The unique constraint on `(organization_id, correlation_id, action_id,
    event_type)` is what makes recording an event idempotent (AG-T032's
    "crash/retry idempotency" evidence): a caller that retries the same
    gateway event after a crash - before or after the original attempt's
    transaction actually committed - must never produce two authoritative
    rows for what is, from the AI traffic's point of view, the same event.
    `session_id` is deliberately excluded from the key: an action can only
    happen once per `(correlation_id, action_id)` regardless of which
    session string a retried request happens to carry.
    """

    __tablename__ = "gateway_event_records"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "correlation_id",
            "action_id",
            "event_type",
            name="uq_gateway_event_identity",
        ),
    )

    correlation_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action_id: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    trust_zone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    payload: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)


class OutboxEntry(CommonEntityMixin, Base):
    """One transactional-outbox row queuing a `GatewayEventRecord` for
    asynchronous downstream publication (to the worker, per ADR-0002/0005).

    `gateway_event_id` is a plain UUID column (not a SQLAlchemy
    `ForeignKey`) for the same dialect-portability reason
    `RegistryRelationship` (AG-T019) uses bare `entity_id` columns rather
    than per-target foreign keys - it keeps this table's migration and
    tests independent of exactly which physical FK/index strategy Postgres
    vs. SQLite would otherwise force; referential integrity between the two
    tables is enforced structurally instead, by always writing both rows in
    the same transaction (`app.services.gateway_events_service.
    record_gateway_event`), never separately.
    """

    __tablename__ = "outbox_entries"

    gateway_event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=OUTBOX_STATUS_PENDING, index=True
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)


__all__ = [
    "MAX_OUTBOX_ATTEMPTS",
    "OUTBOX_STATUS_DEAD_LETTER",
    "OUTBOX_STATUS_PENDING",
    "OUTBOX_STATUS_PUBLISHED",
    "GatewayEventRecord",
    "OutboxEntry",
]
