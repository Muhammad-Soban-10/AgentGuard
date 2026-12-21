"""Approval/Sandbox/Human Oversight repositories (AG-T070-T072; ADR-0001's
`app/repositories/<module>_repository.py`).
"""

from __future__ import annotations

from typing import Any, cast
from uuid import UUID

from app.domain.approval.enums import ApprovalStatus
from app.domain.approval.models import (
    ApprovalDecisionRecord,
    ApprovalRequest,
    SandboxExecutionRecord,
)
from app.repositories.base import OrganizationScopedRepository


class ApprovalRequestRepository(OrganizationScopedRepository[ApprovalRequest]):
    model = ApprovalRequest

    def get_for_update(self, approval_id: UUID) -> ApprovalRequest | None:
        query = self.scope.query(self.model).where(self.model.id == approval_id).with_for_update()
        return self.session.scalar(query)

    def list_pending(self) -> list[ApprovalRequest]:
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).status == ApprovalStatus.PENDING.value)
            .order_by(cast(Any, self.model).created_at)
        )
        return list(self.session.execute(query).scalars().all())


class ApprovalDecisionRepository(OrganizationScopedRepository[ApprovalDecisionRecord]):
    model = ApprovalDecisionRecord

    def list_for_request(self, approval_request_id: UUID) -> list[ApprovalDecisionRecord]:
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).approval_request_id == approval_request_id)
            .order_by(cast(Any, self.model).decided_at)
        )
        return list(self.session.execute(query).scalars().all())


class SandboxExecutionRepository(OrganizationScopedRepository[SandboxExecutionRecord]):
    model = SandboxExecutionRecord

    def list_for_request(self, approval_request_id: UUID) -> list[SandboxExecutionRecord]:
        query = (
            self.scope.query(self.model)
            .where(cast(Any, self.model).approval_request_id == approval_request_id)
            .order_by(cast(Any, self.model).executed_at)
        )
        return list(self.session.execute(query).scalars().all())


__all__ = [
    "ApprovalDecisionRepository",
    "ApprovalRequestRepository",
    "SandboxExecutionRepository",
]
