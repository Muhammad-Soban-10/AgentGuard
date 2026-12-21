"""Audited organization-directory lookup for the dedicated elevated role."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, StringConstraints
from sqlalchemy.orm import Session

from app.api.deps import OrganizationContextDep
from app.core.db import get_db
from app.core.models import Organization
from app.core.org_scope import OrganizationScope
from app.domain.audit.enums import AuditAction, AuditResult
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.security.principal import AuthenticatedPrincipal
from app.services.audit_service import record_for_principal

router = APIRouter(prefix="/organization-admin", tags=["organization administration"])


class DirectoryLookup(BaseModel):
    organization_id: UUID
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=240)]


class DirectoryResult(BaseModel):
    name: str | None
    slug: str | None


@router.post("/lookup")
def lookup(
    payload: DirectoryLookup,
    context: OrganizationContextDep,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permission(Permission.ORGANIZATION_ADMIN))
    ],
    db: Annotated[Session, Depends(get_db)],
) -> DirectoryResult:
    row = db.get(Organization, payload.organization_id)
    record_for_principal(
        db,
        OrganizationScope(context),
        principal,
        action=AuditAction.ADMINISTRATIVE,
        result=AuditResult.SUCCESS if row else AuditResult.FAILURE,
        target_type="organization_directory_lookup",
        target_id=payload.organization_id,
        reason=payload.reason,
    )
    return DirectoryResult(name=row.name if row else None, slug=row.slug if row else None)
