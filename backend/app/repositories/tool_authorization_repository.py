"""Tool Authorization/Action Firewall repositories (AG-T054, AG-T059;
ADR-0001's `app/repositories/<module>_repository.py`).
"""

from __future__ import annotations

import uuid
from typing import Any, cast

from app.domain.tool_authorization.models import ExecutionToken, ToolRiskProfile
from app.repositories.base import OrganizationScopedRepository


class ToolRiskProfileRepository(OrganizationScopedRepository[ToolRiskProfile]):
    model = ToolRiskProfile

    def get_by_tool(self, tool_registry_entry_id: uuid.UUID) -> ToolRiskProfile | None:
        """The (at most one, per the model's unique constraint) risk
        profile for one tool."""
        query = self.scope.query(self.model).where(
            cast(Any, self.model).tool_registry_entry_id == tool_registry_entry_id
        )
        return self.session.execute(query).scalars().first()


class ExecutionTokenRepository(OrganizationScopedRepository[ExecutionToken]):
    model = ExecutionToken


__all__ = ["ExecutionTokenRepository", "ToolRiskProfileRepository"]
