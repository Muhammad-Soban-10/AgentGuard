"""Approval queue API schemas (AG-T070-T072; ADR-0001's `app/schemas/`).

Write-request shapes (`app/api/v1/approval.py`):

- `ApprovalRequestCreateRequest` - the same fields
  `ToolAuthorizationEvaluateRequest` (AG-T060) takes plus `requested_by`
  and an optional `rollback_plan` (AG-T072): the router runs the real
  `authorize_tool_action` pipeline (AG-T055-T058) and only queues an
  `ApprovalRequest` if that decision's action is `approval` - the caller
  cannot fabricate an approval-queue entry for a decision that was
  actually allow/block/modify/sandbox.
- `ApprovalDecisionRequest` - who is approving/denying the request.
- `ApprovalCancelRequest` - who is withdrawing it (AG-T072).
- `SandboxExecutionRequest` - a sandbox/dry-run preview request (AG-T071).

`ApprovalRequestRead`/`SandboxExecutionRead` are `from_attributes` read
schemas - the same reason AG-T060's `ToolRiskProfileRead` needed one: the
ORM entities cannot serve as a FastAPI `response_model` directly.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.domain.approval.enums import SandboxExecutionMode
from app.domain.registry.enums import DataClass


class ApprovalRequestCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    correlation_id: str = Field(min_length=1, max_length=128)
    subject: str = Field(min_length=1, max_length=255)
    agent_id: uuid.UUID
    session_id: uuid.UUID
    delegation_grant_id: uuid.UUID | None = None
    tool_registry_entry_id: uuid.UUID
    target: str = Field(min_length=1, max_length=2048)
    arguments: dict[str, object] = Field(default_factory=dict)
    data_classes: list[DataClass] = Field(default_factory=list, max_length=20)
    requested_by: str = Field(min_length=1, max_length=255)
    rollback_plan: dict[str, object] | None = None


class ApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approver: str = Field(min_length=1, max_length=255)


class ApprovalCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cancelled_by: str = Field(min_length=1, max_length=255)


class SandboxExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: SandboxExecutionMode
    executed_by: str = Field(min_length=1, max_length=255)
    fixture_output: dict[str, object] | None = None


class ApprovalRequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    source_record_id: str | None
    version: int
    tool_registry_entry_id: uuid.UUID
    correlation_id: str
    target: str
    arguments_digest: str
    requested_by: str
    status: str
    risk_summary: dict[str, object]
    resolved_by: str | None
    resolved_at: datetime | None
    required_approvals: int
    expires_at: datetime
    rollback_plan: dict[str, object] | None


class SandboxExecutionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    approval_request_id: uuid.UUID
    mode: str
    output_preview: dict[str, object]
    output_digest: str | None
    executed_by: str
    executed_at: datetime


__all__ = [
    "ApprovalCancelRequest",
    "ApprovalDecisionRequest",
    "ApprovalRequestCreateRequest",
    "ApprovalRequestRead",
    "SandboxExecutionRead",
    "SandboxExecutionRequest",
]
