"""Gateway event / outbox repositories (AG-T032; ADR-0001's
`app/repositories/<module>_repository.py`).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select

from app.domain.gateway_events.models import (
    OUTBOX_STATUS_PENDING,
    GatewayEventRecord,
    OutboxEntry,
)
from app.repositories.base import OrganizationScopedRepository


class GatewayEventRepository(OrganizationScopedRepository[GatewayEventRecord]):
    model = GatewayEventRecord

    def get_by_natural_key(
        self, *, correlation_id: str, action_id: str, event_type: str
    ) -> GatewayEventRecord | None:
        """Look up an existing record by the same natural key the unique
        constraint enforces - the read half of AG-T032's idempotent-record
        flow (`app.services.gateway_events_service.record_gateway_event`):
        check for an existing row before deciding whether to insert one."""
        query = self.scope.query(self.model).where(
            self.model.correlation_id == correlation_id,
            self.model.action_id == action_id,
            self.model.event_type == event_type,
        )
        return self.session.execute(query).scalars().first()


class OutboxEntryRepository(OrganizationScopedRepository[OutboxEntry]):
    model = OutboxEntry

    def get_by_gateway_event_id(self, gateway_event_id: uuid.UUID) -> OutboxEntry | None:
        query = self.scope.query(self.model).where(self.model.gateway_event_id == gateway_event_id)
        return self.session.execute(query).scalars().first()

    def claim_pending_batch(self, *, batch_size: int, now: datetime) -> list[OutboxEntry]:
        """Claim up to `batch_size` pending, due (`available_at <= now`)
        entries for this organization, ordered oldest-first.

        On PostgreSQL this locks the returned rows with `FOR UPDATE SKIP
        LOCKED` - the standard "safe multi-worker queue claim" pattern: a
        concurrent worker calling this at the same time skips whatever rows
        this call already has locked rather than blocking on or
        double-claiming them. SQLite has no row-level locking at all (the
        whole database is effectively single-writer), so `with_for_update`
        is applied conditionally - on SQLite it would either be a silent
        no-op or, depending on SQLAlchemy version, an unsupported-clause
        error; skipping it there is correct (not a workaround) because
        SQLite's own coarser locking already prevents concurrent claim
        conflicts in the one process that has the file open, which is
        exactly what the unit test suite runs against (AG-T008's SQLite/
        Postgres portability approach). This function's actual concurrent-
        multi-worker guarantee is only exercised - deliberately - against
        real Postgres, not SQLite.
        """
        query = (
            self.scope.query(self.model)
            .where(self.model.status == OUTBOX_STATUS_PENDING, self.model.available_at <= now)
            .order_by(self.model.available_at)
            .limit(batch_size)
        )
        if self.session.bind is not None and self.session.bind.dialect.name == "postgresql":
            query = query.with_for_update(skip_locked=True)
        return list(self.session.execute(query).scalars().all())

    def count_by_status(self, status: str) -> int:
        query = select(self.model).where(
            self.model.organization_id == self.scope.organization_id,
            self.model.status == status,
        )
        return len(self.session.execute(query).scalars().all())


__all__ = ["GatewayEventRepository", "OutboxEntryRepository"]
