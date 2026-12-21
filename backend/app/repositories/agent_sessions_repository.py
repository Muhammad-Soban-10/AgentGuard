"""Agent Identity/Delegation/Session Manager repositories (AG-T047-T048;
ADR-0001's `app/repositories/<module>_repository.py`).
"""

from __future__ import annotations

import uuid
from typing import Any, cast

from app.domain.agent_sessions.models import AgentSession, DelegationGrant
from app.repositories.base import OrganizationScopedRepository


class AgentSessionRepository(OrganizationScopedRepository[AgentSession]):
    model = AgentSession


class DelegationGrantRepository(OrganizationScopedRepository[DelegationGrant]):
    model = DelegationGrant

    def list_for_session(self, session_id: uuid.UUID) -> list[DelegationGrant]:
        """Every grant delegated to one session, in this organization -
        the structural mechanism that stands in for a foreign key here
        (see `models.py`'s module docstring), the same shape
        `ContextChunkRepository.list_for_provenance_record` (AG-T042)
        already established."""
        query = self.scope.query(self.model).where(cast(Any, self.model).session_id == session_id)
        return list(self.session.execute(query).scalars().all())


__all__ = ["AgentSessionRepository", "DelegationGrantRepository"]
