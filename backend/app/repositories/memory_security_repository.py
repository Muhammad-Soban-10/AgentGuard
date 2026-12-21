"""Memory/Multi-Agent Security repositories (AG-T061-T062, AG-T065;
ADR-0001's `app/repositories/<module>_repository.py`).
"""

from __future__ import annotations

import uuid
from typing import Any, cast

from app.domain.memory_security.models import (
    AgentMessageEvent,
    MemoryCompartment,
    MemoryProvenanceRecord,
)
from app.repositories.base import OrganizationScopedRepository


class MemoryCompartmentRepository(OrganizationScopedRepository[MemoryCompartment]):
    model = MemoryCompartment

    def list_for_task(self, task_id: str) -> list[MemoryCompartment]:
        query = self.scope.query(self.model).where(cast(Any, self.model).task_id == task_id)
        return list(self.session.execute(query).scalars().all())


class MemoryProvenanceRepository(OrganizationScopedRepository[MemoryProvenanceRecord]):
    model = MemoryProvenanceRecord

    def list_for_compartment(self, compartment_id: uuid.UUID) -> list[MemoryProvenanceRecord]:
        """A compartment's full read/write history, oldest first."""
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).compartment_id == compartment_id)
            .order_by(cast(Any, self.model).created_at)
        )
        return list(self.session.execute(query).scalars().all())


class AgentMessageEventRepository(OrganizationScopedRepository[AgentMessageEvent]):
    model = AgentMessageEvent

    def list_for_task(self, task_id: str) -> list[AgentMessageEvent]:
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).task_id == task_id)
            .order_by(cast(Any, self.model).sent_at)
        )
        return list(self.session.execute(query).scalars().all())

    def list_for_session(self, session_id: uuid.UUID) -> list[AgentMessageEvent]:
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).session_id == session_id)
            .order_by(cast(Any, self.model).sent_at)
        )
        return list(self.session.execute(query).scalars().all())


__all__ = [
    "AgentMessageEventRepository",
    "MemoryCompartmentRepository",
    "MemoryProvenanceRepository",
]
