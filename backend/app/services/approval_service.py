"""Approval/Sandbox/Human Oversight orchestration (AG-T070-T072; ADR-0001's
`app/services/<module>_service.py`).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.domain.approval.dual_control import (
    DEFAULT_APPROVAL_TTL,
    determine_required_approvals,
    is_approval_expired,
)
from app.domain.approval.enums import ApprovalStatus, SandboxExecutionMode
from app.domain.approval.models import (
    ApprovalDecisionRecord,
    ApprovalRequest,
    SandboxExecutionRecord,
)
from app.domain.approval.sandbox import SandboxPreviewResult, build_sandbox_preview
from app.domain.tool_authorization.policy_engine import PolicyAction
from app.repositories.approval_repository import (
    ApprovalDecisionRepository,
    ApprovalRequestRepository,
    SandboxExecutionRepository,
)
from app.services.tool_authorization_service import ToolAuthorizationOutcome


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ApprovalNotEligibleError(ValueError):
    """Raised when trying to queue an approval request from a decision
    that was not `PolicyAction.APPROVAL` (AG-T057) - the same "reject at
    the boundary, never silently accept" shape `TokenNotEligibleError`
    (AG-T059) already established for execution-token issuance."""


class ApprovalNotPendingError(ValueError):
    """Raised by `cancel_request`/`record_sandbox_execution` when the
    target `ApprovalRequest` is not (or is no longer) `PENDING` -
    cancelling or sandbox-previewing an already-resolved request would
    either silently no-op or preview something no longer up for
    decision."""


def create_approval_request(
    session: Session,
    scope: OrganizationScope,
    *,
    outcome: ToolAuthorizationOutcome,
    requested_by: str,
    rollback_plan: dict[str, object] | None = None,
    ttl: timedelta = DEFAULT_APPROVAL_TTL,
    now: datetime | None = None,
) -> ApprovalRequest:
    if outcome.decision.action != PolicyAction.APPROVAL:
        raise ApprovalNotEligibleError(
            f"decision action {outcome.decision.action.value!r} does not require approval"
        )
    resolved_now = now or _utcnow()
    repo = ApprovalRequestRepository(session, scope)
    return repo.add(
        ApprovalRequest(
            tool_registry_entry_id=outcome.request.tool_registry_entry_id,
            correlation_id=outcome.request.correlation_id,
            target=outcome.request.target,
            arguments_digest=outcome.request.arguments_digest,
            requested_by=requested_by,
            status=ApprovalStatus.PENDING.value,
            risk_summary={
                "action": outcome.decision.action.value,
                "policy_version": outcome.decision.policy_version,
                "reason_codes": list(outcome.decision.reason_codes),
                "human_reasons": list(outcome.human_reasons),
                "obligations": list(outcome.obligations),
            },
            required_approvals=determine_required_approvals(outcome.decision.reason_codes),
            expires_at=resolved_now + ttl,
            rollback_plan=rollback_plan,
        )
    )


def get_approval_request(
    session: Session, scope: OrganizationScope, approval_request_id: uuid.UUID
) -> ApprovalRequest | None:
    return ApprovalRequestRepository(session, scope).get(approval_request_id)


def list_pending_approvals(
    session: Session, scope: OrganizationScope, *, now: datetime | None = None
) -> list[ApprovalRequest]:
    """The live queue: every `PENDING` request, with any that have quietly
    passed their timeout swept to `EXPIRED` first (AG-T072) so the queue
    never shows an approver a request that can no longer be decided."""
    resolved_now = now or _utcnow()
    repo = ApprovalRequestRepository(session, scope)
    pending = repo.list_pending()
    still_pending: list[ApprovalRequest] = []
    for row in pending:
        if is_approval_expired(expires_at=row.expires_at, now=resolved_now):
            row.status = ApprovalStatus.EXPIRED.value
            repo.save(row)
        else:
            still_pending.append(row)
    return still_pending


def list_approval_decisions(
    session: Session, scope: OrganizationScope, approval_request_id: uuid.UUID
) -> list[ApprovalDecisionRecord]:
    return ApprovalDecisionRepository(session, scope).list_for_request(approval_request_id)


def _expire_if_due(
    repo: ApprovalRequestRepository, row: ApprovalRequest, now: datetime
) -> ApprovalRequest:
    if row.status == ApprovalStatus.PENDING.value and is_approval_expired(
        expires_at=row.expires_at, now=now
    ):
        row.status = ApprovalStatus.EXPIRED.value
        return repo.save(row)
    return row


def approve_request(
    session: Session,
    scope: OrganizationScope,
    approval_request_id: uuid.UUID,
    *,
    approver: str,
    now: datetime | None = None,
) -> ApprovalRequest | None:
    """Record one approver's approval (AG-T072's dual control). Idempotent
    per approver - the same approver approving twice counts once toward
    `required_approvals`. Only once distinct approvals reach the
    request's `required_approvals` threshold does the request transition
    to `APPROVED`, recording the approver who crossed that threshold as
    the final `resolved_by`; until then it remains `PENDING` even though a
    decision has been recorded. A request that has passed its timeout is
    swept to `EXPIRED` first and the approval is not applied - a decision
    that arrives after the deadline is too late, the same "timeout wins"
    posture a real change-control process would take."""
    resolved_now = now or _utcnow()
    repo = ApprovalRequestRepository(session, scope)
    row = repo.get_for_update(approval_request_id)
    if row is None:
        return None
    row = _expire_if_due(repo, row, resolved_now)
    if row.status != ApprovalStatus.PENDING.value:
        return row

    decision_repo = ApprovalDecisionRepository(session, scope)
    existing_approvers = {
        decision.approver
        for decision in decision_repo.list_for_request(approval_request_id)
        if decision.decision == ApprovalStatus.APPROVED.value
    }
    if approver not in existing_approvers:
        decision_repo.add(
            ApprovalDecisionRecord(
                approval_request_id=approval_request_id,
                approver=approver,
                decision=ApprovalStatus.APPROVED.value,
                decided_at=resolved_now,
            )
        )
        existing_approvers = existing_approvers | {approver}

    if len(existing_approvers) < row.required_approvals:
        return row

    row.status = ApprovalStatus.APPROVED.value
    row.resolved_by = approver
    row.resolved_at = resolved_now
    return repo.save(row)


def deny_request(
    session: Session,
    scope: OrganizationScope,
    approval_request_id: uuid.UUID,
    *,
    approver: str,
    now: datetime | None = None,
) -> ApprovalRequest | None:
    """A single denial resolves the request immediately, regardless of
    `required_approvals` - the same escalation-only, "either signal is
    enough" philosophy `memory_security.contamination` (AG-T063) and
    `tool_authorization.policy_engine` (AG-T057) already established:
    dual control raises the bar to *approve*, it never raises the bar to
    *deny*."""
    resolved_now = now or _utcnow()
    repo = ApprovalRequestRepository(session, scope)
    row = repo.get_for_update(approval_request_id)
    if row is None:
        return None
    row = _expire_if_due(repo, row, resolved_now)
    if row.status != ApprovalStatus.PENDING.value:
        return row

    ApprovalDecisionRepository(session, scope).add(
        ApprovalDecisionRecord(
            approval_request_id=approval_request_id,
            approver=approver,
            decision=ApprovalStatus.DENIED.value,
            decided_at=resolved_now,
        )
    )
    row.status = ApprovalStatus.DENIED.value
    row.resolved_by = approver
    row.resolved_at = resolved_now
    return repo.save(row)


def cancel_request(
    session: Session,
    scope: OrganizationScope,
    approval_request_id: uuid.UUID,
    *,
    cancelled_by: str,
    now: datetime | None = None,
) -> ApprovalRequest | None:
    """Withdraw a still-pending request (AG-T072). Idempotent and final,
    the same shape `approve_request`/`deny_request` already give: cancelling
    an already-resolved request is a safe no-op that returns its existing
    (unchanged) terminal state rather than raising."""
    resolved_now = now or _utcnow()
    repo = ApprovalRequestRepository(session, scope)
    row = repo.get_for_update(approval_request_id)
    if row is None:
        return None
    row = _expire_if_due(repo, row, resolved_now)
    if row.status != ApprovalStatus.PENDING.value:
        return row

    row.status = ApprovalStatus.CANCELLED.value
    row.resolved_by = cancelled_by
    row.resolved_at = resolved_now
    return repo.save(row)


def record_sandbox_execution(
    session: Session,
    scope: OrganizationScope,
    approval_request_id: uuid.UUID,
    *,
    mode: SandboxExecutionMode,
    executed_by: str,
    fixture_output: dict[str, object] | None = None,
    now: datetime | None = None,
) -> SandboxExecutionRecord | None:
    """Run and persist one isolated sandbox/dry-run preview (AG-T071)
    against a still-`PENDING` request. Returns `None` if the request does
    not exist in this organization; raises `ApprovalNotPendingError` if it
    exists but has already been resolved - previewing a decided request
    makes no sense and would otherwise silently succeed against stale
    data."""
    resolved_now = now or _utcnow()
    approval_repo = ApprovalRequestRepository(session, scope)
    row = approval_repo.get(approval_request_id)
    if row is None:
        return None
    row = _expire_if_due(approval_repo, row, resolved_now)
    if row.status != ApprovalStatus.PENDING.value:
        raise ApprovalNotPendingError(
            f"approval_request {approval_request_id} is {row.status!r}, not pending"
        )

    preview: SandboxPreviewResult = build_sandbox_preview(
        mode=mode,
        target=row.target,
        arguments_digest=row.arguments_digest,
        risk_summary=row.risk_summary,
        fixture_output=fixture_output,
    )
    sandbox_repo = SandboxExecutionRepository(session, scope)
    return sandbox_repo.add(
        SandboxExecutionRecord(
            approval_request_id=approval_request_id,
            mode=preview.mode.value,
            output_preview=preview.output_preview,
            output_digest=preview.output_digest,
            executed_by=executed_by,
            executed_at=resolved_now,
        )
    )


def list_sandbox_executions(
    session: Session, scope: OrganizationScope, approval_request_id: uuid.UUID
) -> list[SandboxExecutionRecord]:
    return SandboxExecutionRepository(session, scope).list_for_request(approval_request_id)


__all__ = [
    "ApprovalNotEligibleError",
    "ApprovalNotPendingError",
    "approve_request",
    "cancel_request",
    "create_approval_request",
    "deny_request",
    "get_approval_request",
    "list_approval_decisions",
    "list_pending_approvals",
    "list_sandbox_executions",
    "record_sandbox_execution",
]
