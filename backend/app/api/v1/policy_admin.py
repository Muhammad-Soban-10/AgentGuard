"""Policy administration API routes (AG-T081; ADR-0001: routers stay thin,
one service-method call per endpoint).

Every endpoint here is gated on `Permission.POLICY_EDIT` - not
`Permission.READ` the way `investigation.py` gates its own (read-heavy)
endpoints. `app/security/permissions.py`'s own docstring names "policy
edit" as one of the five permission categories AG-T007 was built for, and
only the `admin` role holds it - policy document content (including
who has ever imported/activated which version) is administrative,
sensitive configuration, not general read/investigate data, so even the
read endpoints here stay behind the stricter permission rather than
`Permission.READ`.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipalDep, OrganizationContextDep
from app.core.db import get_db
from app.core.org_scope import OrganizationScope
from app.domain.audit.enums import AuditAction
from app.domain.policy_admin.models import PolicyVersion
from app.domain.policy_admin.rule_dsl import (
    PolicyChangePreview,
    PolicyContentError,
    PolicyEvaluationResult,
    PolicyTestRunSummary,
)
from app.schemas.policy_admin import (
    ActivatePolicyVersionRequest,
    PolicyEvaluationRequest,
    PolicyVersionImportRequest,
    PolicyVersionRead,
)
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services import audit_service, policy_admin_service
from app.services.policy_admin_service import (
    NoActivePolicyError,
    PolicyVersionNotActivatableError,
    PolicyVersionNotFoundError,
)

router = APIRouter(prefix="/policy-admin", tags=["policy-admin"])

DbDep = Annotated[Session, Depends(get_db)]
PolicyEditPrincipalDep = Annotated[
    CurrentPrincipalDep, Depends(require_permission(Permission.POLICY_EDIT))
]


def _not_found(exc: PolicyVersionNotFoundError | NoActivePolicyError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.post("/versions", response_model=PolicyVersionRead, status_code=status.HTTP_201_CREATED)
def import_policy_version(
    payload: PolicyVersionImportRequest,
    principal: PolicyEditPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> PolicyVersion:
    scope = OrganizationScope(context)
    try:
        imported = policy_admin_service.import_policy_version(
            db,
            scope,
            policy_id=payload.policy_id,
            content=payload.content,
            source="import",
            created_by=principal.subject,
            change_summary=payload.change_summary,
        )
    except PolicyContentError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    # Spec §8.5: "audit ... policy/rule changes". Recorded on the request's
    # own session so the audit row and the policy version commit or roll
    # back together - an audited change that did not happen, or a change
    # with no audit row, are both wrong.
    audit_service.record_for_principal(
        db,
        scope,
        principal,
        action=AuditAction.POLICY_CHANGE,
        target_type="policy_version",
        target_id=imported.id,
        reason="policy version imported",
        change_summary={
            "policy_id": imported.policy_id,
            "version": imported.version,
            "source": "import",
            "summary": payload.change_summary,
        },
    )
    return imported


@router.get("/policies", response_model=list[str])
def list_known_policy_ids(
    _principal: PolicyEditPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> list[str]:
    return policy_admin_service.list_known_policy_ids(db, OrganizationScope(context))


@router.get("/policies/{policy_id}/versions", response_model=list[PolicyVersionRead])
def list_policy_versions(
    policy_id: str, _principal: PolicyEditPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> list[PolicyVersion]:
    return policy_admin_service.list_policy_versions(db, OrganizationScope(context), policy_id)


@router.get("/policies/{policy_id}/active", response_model=PolicyVersionRead)
def get_active_policy_version(
    policy_id: str, _principal: PolicyEditPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> PolicyVersion:
    active = policy_admin_service.get_active_policy_version(
        db, OrganizationScope(context), policy_id
    )
    if active is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"policy {policy_id!r} has no active version",
        )
    return active


@router.get("/versions/{version_id}", response_model=PolicyVersionRead)
def get_policy_version(
    version_id: uuid.UUID,
    _principal: PolicyEditPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> PolicyVersion:
    try:
        return policy_admin_service.get_policy_version(db, OrganizationScope(context), version_id)
    except PolicyVersionNotFoundError as exc:
        raise _not_found(exc) from exc


@router.get("/versions/{version_id}/preview", response_model=PolicyChangePreview)
def preview_policy_version_change(
    version_id: uuid.UUID,
    _principal: PolicyEditPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> PolicyChangePreview:
    try:
        return policy_admin_service.preview_change(db, OrganizationScope(context), version_id)
    except PolicyVersionNotFoundError as exc:
        raise _not_found(exc) from exc


@router.post("/versions/{version_id}/test", response_model=PolicyTestRunSummary)
def run_policy_version_tests(
    version_id: uuid.UUID,
    _principal: PolicyEditPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> PolicyTestRunSummary:
    try:
        return policy_admin_service.run_policy_version_tests(
            db, OrganizationScope(context), version_id
        )
    except PolicyVersionNotFoundError as exc:
        raise _not_found(exc) from exc


@router.post("/policies/{policy_id}/activate", response_model=PolicyVersionRead)
def activate_policy_version(
    policy_id: str,
    payload: ActivatePolicyVersionRequest,
    principal: PolicyEditPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> PolicyVersion:
    scope = OrganizationScope(context)
    previous = policy_admin_service.get_active_policy_version(db, scope, policy_id)
    try:
        activated = policy_admin_service.activate_policy_version(
            db, scope, policy_id=policy_id, version=payload.version
        )
    except PolicyVersionNotFoundError as exc:
        raise _not_found(exc) from exc
    except PolicyVersionNotActivatableError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    # Which version was superseded is the single most useful fact in a
    # policy-change audit trail - it is what makes a rollback reviewable.
    audit_service.record_for_principal(
        db,
        scope,
        principal,
        action=AuditAction.POLICY_CHANGE,
        target_type="policy_version",
        target_id=activated.id,
        reason="policy version activated",
        change_summary={
            "policy_id": policy_id,
            "activated_version": activated.version,
            "previous_active_version": None if previous is None else previous.version,
        },
    )
    return activated


@router.post("/policies/{policy_id}/evaluate", response_model=PolicyEvaluationResult)
def evaluate_active_policy(
    policy_id: str,
    payload: PolicyEvaluationRequest,
    _principal: PolicyEditPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> PolicyEvaluationResult:
    try:
        return policy_admin_service.evaluate_active_policy(
            db, OrganizationScope(context), policy_id=policy_id, facts=payload.facts
        )
    except NoActivePolicyError as exc:
        raise _not_found(exc) from exc
