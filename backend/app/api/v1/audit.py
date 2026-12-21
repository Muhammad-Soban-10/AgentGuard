"""Audit trail API (spec §8.5, FR-039; ADR-0001: thin routers).

Read-only: there is no POST. Every write to this table happens inside the
privileged operation being audited, via `audit_service.record*`.

Gated on `Permission.AUDIT_READ` rather than `Permission.READ`, so holding
read access to a registry does not implicitly grant read access to the
complete record of everyone's activity - only the Auditor and Admin roles
carry it.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipalDep, OrganizationContextDep
from app.core.db import get_db
from app.core.errors import ERROR_RESPONSES
from app.core.org_scope import OrganizationScope
from app.core.pagination import Page, PageParamsDep, build_page
from app.domain.audit.enums import AuditAction, AuditResult
from app.schemas.audit import AuditRecordRead
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services import audit_service

router = APIRouter(prefix="/audit", tags=["audit"])

DbDep = Annotated[Session, Depends(get_db)]
AuditPrincipalDep = Annotated[
    CurrentPrincipalDep, Depends(require_permission(Permission.AUDIT_READ))
]


@router.get("/records", response_model=Page[AuditRecordRead], responses=ERROR_RESPONSES)
def list_audit_records(
    _principal: AuditPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
    action: Annotated[AuditAction | None, Query(description="Filter by action category.")] = None,
    result: Annotated[AuditResult | None, Query(description="Filter by outcome.")] = None,
    target_type: Annotated[str | None, Query(max_length=64)] = None,
    target_id: Annotated[str | None, Query(max_length=64)] = None,
    correlation_id: Annotated[str | None, Query(max_length=64)] = None,
) -> Page[AuditRecordRead]:
    rows, total = audit_service.page_audit_records(
        db,
        OrganizationScope(context),
        params,
        action=action,
        result=result,
        target_type=target_type,
        target_id=target_id,
        correlation_id=correlation_id,
    )
    return build_page([AuditRecordRead.model_validate(row) for row in rows], total, params)


@router.get(
    "/records/{target_type}/{target_id}",
    response_model=list[AuditRecordRead],
    responses=ERROR_RESPONSES,
)
def list_audit_records_for_target(
    target_type: str,
    target_id: str,
    _principal: AuditPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> list[AuditRecordRead]:
    """The full, ordered history for one target - the "what happened to this
    policy/approval/asset" view, which is the question an auditor asks far
    more often than "what happened at 14:05"."""
    rows = audit_service.list_for_target(db, OrganizationScope(context), target_type, target_id)
    return [AuditRecordRead.model_validate(row) for row in rows]


__all__ = ["router"]
