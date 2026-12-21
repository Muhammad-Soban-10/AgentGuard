"""Approval/Sandbox/Human Oversight entities (AG-T070-T072; spec module 10,
ADR-0001).

`ApprovalRequest`, created only from a tool-authorization decision whose
`action` was `approval` (AG-T057) - the queue item an approver reviews.
`risk_summary` freezes AG-T057-T058's decision (action, policy version,
reason codes, human-readable reasons, obligations) at the moment the
request was created, so the "change preview" an approver sees is exactly
what was decided, not a live re-evaluation that could drift if the tool's
risk profile changes while the request sits in the queue - `target`/
`arguments_digest` are likewise frozen copies of the deciding
`ToolAuthorizationRequest` (AG-T055), not references that could point at
a since-changed record. `tool_registry_entry_id` is a bare `Uuid`, not a
FK - the standing no-cross-table-FK convention.

`required_approvals`/`expires_at`/`rollback_plan` (AG-T072) extend that
same request with policy-driven dual control, a timeout, and a recorded
rollback plan; `resolved_by`/`resolved_at` remain the *final* resolution
(the approver whose decision crossed the required-approvals threshold, or
who denied/cancelled it), while the full per-approver history lives in
`ApprovalDecisionRecord` below.

`SandboxExecutionRecord` (AG-T071) records one isolated dry-run preview
against an `ApprovalRequest`; it never resolves the request and never
mints an `ExecutionToken`."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import JSON, DateTime, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.db import Base
from app.core.identifiers import IdentifierError
from app.core.models import CommonEntityMixin
from app.domain.approval.dual_control import DEFAULT_APPROVAL_TTL
from app.domain.approval.enums import ApprovalStatus, SandboxExecutionMode


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _default_expires_at() -> datetime:
    return _utcnow() + DEFAULT_APPROVAL_TTL


def _validate_enum_member(enum_cls: type[StrEnum], field: str, value: str) -> str:
    try:
        enum_cls(value)
    except ValueError as exc:
        allowed = ", ".join(member.value for member in enum_cls)
        raise IdentifierError(f"{field} {value!r} must be one of: {allowed}") from exc
    return value


class ApprovalRequest(CommonEntityMixin, Base):
    """One queued approval request (AG-T070-T072)."""

    __tablename__ = "approval_requests"

    tool_registry_entry_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    correlation_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    target: Mapped[str] = mapped_column(String(2048), nullable=False)
    arguments_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_by: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ApprovalStatus.PENDING.value
    )
    risk_summary: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    resolved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # AG-T072: dual control, timeout, rollback metadata.
    required_approvals: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_default_expires_at
    )
    rollback_plan: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)

    @validates("status")
    def _validate_status(self, _key: str, value: str) -> str:
        return _validate_enum_member(ApprovalStatus, "status", value)


class ApprovalDecisionRecord(CommonEntityMixin, Base):
    """One approver's individual approve/deny decision against an
    `ApprovalRequest` (AG-T072). Kept as its own append-only history table
    - distinct from `ApprovalRequest.resolved_by`/`resolved_at`, which only
    ever holds the single decision that resolved the request - so a
    dual-control request's full audit trail (who approved, in what order)
    survives even though only one of those decisions is the "final" one.
    `approval_request_id` is a bare `Uuid`, not a FK, the standing
    convention every other module already follows."""

    __tablename__ = "approval_decision_records"

    approval_request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    approver: Mapped[str] = mapped_column(String(255), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class SandboxExecutionRecord(CommonEntityMixin, Base):
    """One isolated sandbox/dry-run preview against an `ApprovalRequest`
    (AG-T071). `output_preview` has already been redacted (AG-T067's DLP
    scanner, or built from AgentGuard's own already-known request fields)
    before it ever reaches this row - see
    `app.domain.approval.sandbox.build_sandbox_preview`."""

    __tablename__ = "sandbox_execution_records"

    approval_request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    output_preview: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    output_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    executed_by: Mapped[str] = mapped_column(String(255), nullable=False)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    @validates("mode")
    def _validate_mode(self, _key: str, value: str) -> str:
        return _validate_enum_member(SandboxExecutionMode, "mode", value)


__all__ = ["ApprovalDecisionRecord", "ApprovalRequest", "SandboxExecutionRecord"]
