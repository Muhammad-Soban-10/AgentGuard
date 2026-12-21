"""Approval queue / change preview API routes (AG-T070-T072; ADR-0001:
routers stay thin, one service-method call per endpoint).

Permission mapping is a documented judgment call, the same footing as
`tool_authorization.py`'s: `POST /approvals` (submitting one's own tool-
call attempt for review, when its decision turns out to require approval)
is gated on `Permission.READ` - the same reasoning `evaluate` uses, since
this is effectively "evaluate, and queue it if it needs approval," not an
administrative write. Listing the queue, viewing one request's change
preview, resolving it, cancelling it, and running a sandbox preview
against it (all `Permission.APPROVAL`) are gated to that permission
specifically - the approval queue is the approver's own surface, not
something every read-permitted caller should be able to browse or act on;
AG-T072's cancel endpoint follows the same reasoning rather than being
opened to the original submitter, since an unrestricted "anyone can
cancel anyone's pending request" would let a read-permitted caller starve
the queue.

`POST /approvals` deliberately re-runs the real `authorize_tool_action`
pipeline (AG-T055-T058) rather than accepting a caller-supplied decision,
for the same "never trust a duplicate of data the server already owns"
reason `evaluate` looks up a tool's `side_effect_class` from the registry
itself (AG-T060)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipalDep, OrganizationContextDep
from app.core.db import get_db
from app.core.errors import ERROR_RESPONSES
from app.core.org_scope import OrganizationScope
from app.core.pagination import Page, PageParamsDep, build_page
from app.domain.approval.models import ApprovalRequest, SandboxExecutionRecord
from app.domain.approval.sandbox import SandboxPreviewNotEligibleError
from app.domain.audit.enums import AuditAction
from app.domain.registry.enums import SideEffectClass
from app.schemas.approval import (
    ApprovalCancelRequest,
    ApprovalDecisionRequest,
    ApprovalRequestCreateRequest,
    ApprovalRequestRead,
    SandboxExecutionRead,
    SandboxExecutionRequest,
)
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services import audit_service, registry_service
from app.services.approval_service import (
    ApprovalNotEligibleError,
    ApprovalNotPendingError,
    approve_request,
    cancel_request,
    create_approval_request,
    deny_request,
    get_approval_request,
    list_pending_approvals,
    list_sandbox_executions,
    record_sandbox_execution,
)
from app.services.tool_authorization_service import authorize_tool_action

router = APIRouter(prefix="/approvals", tags=["approvals"])

DbDep = Annotated[Session, Depends(get_db)]
ReadPrincipalDep = Annotated[CurrentPrincipalDep, Depends(require_permission(Permission.READ))]
ApprovalPrincipalDep = Annotated[
    CurrentPrincipalDep, Depends(require_permission(Permission.APPROVAL))
]


def _not_found(approval_request_id: uuid.UUID) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"approval_request {approval_request_id} not found",
    )


@router.post("", response_model=ApprovalRequestRead, status_code=status.HTTP_201_CREATED)
def create_approval(
    payload: ApprovalRequestCreateRequest,
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ApprovalRequest:
    scope = OrganizationScope(context)
    tool = registry_service.get_tool_registry_entry(db, scope, payload.tool_registry_entry_id)
    if tool is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"tool_registry_entry {payload.tool_registry_entry_id} not found",
        )
    outcome = authorize_tool_action(
        db,
        scope,
        correlation_id=payload.correlation_id,
        subject=payload.subject,
        agent_id=payload.agent_id,
        session_id=payload.session_id,
        tool_registry_entry_id=payload.tool_registry_entry_id,
        target=payload.target,
        arguments=payload.arguments,
        side_effect_class=SideEffectClass(tool.side_effect_class),
        delegation_grant_id=payload.delegation_grant_id,
        data_classes=[value.value for value in payload.data_classes],
    )
    try:
        return create_approval_request(
            db,
            scope,
            outcome=outcome,
            requested_by=payload.requested_by,
            rollback_plan=payload.rollback_plan,
        )
    except ApprovalNotEligibleError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("", response_model=Page[ApprovalRequestRead], responses=ERROR_RESPONSES)
def list_pending(
    _principal: ApprovalPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
) -> Page[ApprovalRequestRead]:
    rows = list_pending_approvals(db, OrganizationScope(context))
    window = rows[params.offset : params.offset + params.limit]
    return build_page(
        [ApprovalRequestRead.model_validate(row) for row in window], len(rows), params
    )


@router.get("/{approval_request_id}", response_model=ApprovalRequestRead)
def get_approval(
    approval_request_id: uuid.UUID,
    _principal: ApprovalPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ApprovalRequest:
    row = get_approval_request(db, OrganizationScope(context), approval_request_id)
    if row is None:
        raise _not_found(approval_request_id)
    return row


@router.post("/{approval_request_id}/approve", response_model=ApprovalRequestRead)
def approve(
    approval_request_id: uuid.UUID,
    payload: ApprovalDecisionRequest,
    principal: ApprovalPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ApprovalRequest:
    scope = OrganizationScope(context)
    row = approve_request(db, scope, approval_request_id, approver=principal.subject)
    if row is None:
        raise _not_found(approval_request_id)
    audit_service.record_for_principal(
        db,
        scope,
        principal,
        action=AuditAction.APPROVAL,
        target_type="approval_request",
        target_id=approval_request_id,
        reason="approval request approved",
        change_summary={"status": row.status, "approver": principal.subject},
    )
    return row


@router.post("/{approval_request_id}/deny", response_model=ApprovalRequestRead)
def deny(
    approval_request_id: uuid.UUID,
    payload: ApprovalDecisionRequest,
    principal: ApprovalPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ApprovalRequest:
    scope = OrganizationScope(context)
    row = deny_request(db, scope, approval_request_id, approver=principal.subject)
    if row is None:
        raise _not_found(approval_request_id)
    audit_service.record_for_principal(
        db,
        scope,
        principal,
        action=AuditAction.APPROVAL,
        target_type="approval_request",
        target_id=approval_request_id,
        reason="approval request denied",
        change_summary={"status": row.status, "approver": principal.subject},
    )
    return row


@router.post("/{approval_request_id}/cancel", response_model=ApprovalRequestRead)
def cancel(
    approval_request_id: uuid.UUID,
    payload: ApprovalCancelRequest,
    principal: ApprovalPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ApprovalRequest:
    scope = OrganizationScope(context)
    row = cancel_request(db, scope, approval_request_id, cancelled_by=payload.cancelled_by)
    if row is None:
        raise _not_found(approval_request_id)
    audit_service.record_for_principal(
        db,
        scope,
        principal,
        action=AuditAction.APPROVAL,
        target_type="approval_request",
        target_id=approval_request_id,
        reason="approval request cancelled",
        change_summary={"status": row.status, "cancelled_by": payload.cancelled_by},
    )
    return row


@router.post(
    "/{approval_request_id}/sandbox",
    response_model=SandboxExecutionRead,
    status_code=status.HTTP_201_CREATED,
)
def sandbox_preview(
    approval_request_id: uuid.UUID,
    payload: SandboxExecutionRequest,
    _principal: ApprovalPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> SandboxExecutionRecord:
    try:
        record = record_sandbox_execution(
            db,
            OrganizationScope(context),
            approval_request_id,
            mode=payload.mode,
            executed_by=payload.executed_by,
            fixture_output=payload.fixture_output,
        )
    except ApprovalNotPendingError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except SandboxPreviewNotEligibleError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if record is None:
        raise _not_found(approval_request_id)
    return record


@router.get("/{approval_request_id}/sandbox", response_model=list[SandboxExecutionRead])
def list_sandbox_previews(
    approval_request_id: uuid.UUID,
    _principal: ApprovalPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> list[SandboxExecutionRecord]:
    if get_approval_request(db, OrganizationScope(context), approval_request_id) is None:
        raise _not_found(approval_request_id)
    return list_sandbox_executions(db, OrganizationScope(context), approval_request_id)


__all__ = ["router"]
