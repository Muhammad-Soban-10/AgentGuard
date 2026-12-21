"""Agent session and delegation API (spec §5.4 `/agent-sessions`,
`/delegations`; AG-T047-T050. ADR-0001: thin routers).

Permission mapping, documented as a judgment call like every other router
here: reads are `Permission.READ`; issuing a session or a delegation grant
is `Permission.ACTION_EXECUTION`, because a delegation grant is precisely
the artifact that lets an agent act - handing one out is the most
consequential non-policy write in this system, and gating it behind the
same permission as the action it enables is the least surprising mapping.
Revocation is deliberately *also* `ACTION_EXECUTION` rather than something
looser: an over-permissive revoke is a denial-of-service on a running
agent.

Every write here is audited (§8.5: "state-changing actions"), with the
grant's shape - actions/resources/data classes, not their values' contents -
in the change summary.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipalDep, OrganizationContextDep
from app.core.db import get_db
from app.core.errors import ERROR_RESPONSES
from app.core.org_scope import OrganizationScope
from app.core.pagination import Page, PageParamsDep, build_page
from app.domain.agent_sessions.models import AgentSession, DelegationGrant
from app.domain.audit.enums import AuditAction
from app.repositories.agent_sessions_repository import (
    AgentSessionRepository,
    DelegationGrantRepository,
)
from app.schemas.agent_sessions import (
    AgentSessionCreate,
    AgentSessionRead,
    DelegationGrantCreate,
    DelegationGrantRead,
    EffectiveScopeRead,
)
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services import agent_sessions_service, audit_service

router = APIRouter(tags=["agent-sessions"])

DbDep = Annotated[Session, Depends(get_db)]
ReadPrincipalDep = Annotated[CurrentPrincipalDep, Depends(require_permission(Permission.READ))]
IssuePrincipalDep = Annotated[
    CurrentPrincipalDep, Depends(require_permission(Permission.ACTION_EXECUTION))
]


def _session_not_found(session_id: uuid.UUID) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"agent_session {session_id} not found"
    )


# --- agent sessions ---------------------------------------------------------


@router.get("/agent-sessions", response_model=Page[AgentSessionRead], responses=ERROR_RESPONSES)
def list_agent_sessions(
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
) -> Page[AgentSessionRead]:
    rows, total = AgentSessionRepository(db, OrganizationScope(context)).list_page(params)
    return build_page([AgentSessionRead.model_validate(row) for row in rows], total, params)


@router.post(
    "/agent-sessions",
    response_model=AgentSessionRead,
    status_code=status.HTTP_201_CREATED,
    responses=ERROR_RESPONSES,
)
def create_agent_session(
    payload: AgentSessionCreate,
    principal: IssuePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> AgentSession:
    scope = OrganizationScope(context)
    created = agent_sessions_service.create_session(
        db,
        scope,
        agent_id=payload.agent_id,
        subject=payload.subject,
        task=payload.task,
        purpose=payload.purpose,
        expires_at=payload.expires_at,
    )
    audit_service.record_for_principal(
        db,
        scope,
        principal,
        action=AuditAction.STATE_CHANGE,
        target_type="agent_session",
        target_id=created.id,
        reason="agent session issued",
        change_summary={
            "agent_id": str(payload.agent_id),
            "subject": payload.subject,
            "task": payload.task,
            "expires_at": payload.expires_at.isoformat(),
        },
    )
    return created


@router.get(
    "/agent-sessions/{session_id}", response_model=AgentSessionRead, responses=ERROR_RESPONSES
)
def get_agent_session(
    session_id: uuid.UUID,
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> AgentSession:
    row = agent_sessions_service.get_session(db, OrganizationScope(context), session_id)
    if row is None:
        raise _session_not_found(session_id)
    return row


@router.post(
    "/agent-sessions/{session_id}/revoke",
    response_model=AgentSessionRead,
    responses=ERROR_RESPONSES,
)
def revoke_agent_session(
    session_id: uuid.UUID,
    principal: IssuePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> AgentSession:
    scope = OrganizationScope(context)
    row = agent_sessions_service.revoke_session(db, scope, session_id)
    if row is None:
        raise _session_not_found(session_id)
    audit_service.record_for_principal(
        db,
        scope,
        principal,
        action=AuditAction.STATE_CHANGE,
        target_type="agent_session",
        target_id=session_id,
        reason="agent session revoked",
        change_summary={"status": row.status},
    )
    return row


@router.get(
    "/agent-sessions/{session_id}/effective-scope",
    response_model=EffectiveScopeRead,
    responses=ERROR_RESPONSES,
)
def get_effective_scope(
    session_id: uuid.UUID,
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> EffectiveScopeRead:
    """AG-T049's effective scope, recomputed from a fresh read - never a
    cached value, because a revoked session or an expired grant must stop
    authorizing immediately rather than at the next cache expiry."""
    scope = OrganizationScope(context)
    if agent_sessions_service.get_session(db, scope, session_id) is None:
        raise _session_not_found(session_id)
    actions = agent_sessions_service.effective_scope_for_session(db, scope, session_id)
    return EffectiveScopeRead(session_id=session_id, actions=sorted(actions))


# --- delegation grants ------------------------------------------------------


@router.get("/delegations", response_model=Page[DelegationGrantRead], responses=ERROR_RESPONSES)
def list_delegations(
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
    session_id: Annotated[
        uuid.UUID | None, Query(description="Only grants delegated to this session.")
    ] = None,
) -> Page[DelegationGrantRead]:
    scope = OrganizationScope(context)
    repo = DelegationGrantRepository(db, scope)
    if session_id is not None:
        # Filtered by session: a session's grant list is small and bounded
        # by design, so it is paged in memory rather than adding a second
        # query path with its own scope handling.
        rows = repo.list_for_session(session_id)
        window = rows[params.offset : params.offset + params.limit]
        return build_page(
            [DelegationGrantRead.model_validate(row) for row in window], len(rows), params
        )
    page_rows, total = repo.list_page(params)
    return build_page([DelegationGrantRead.model_validate(row) for row in page_rows], total, params)


@router.post(
    "/delegations",
    response_model=DelegationGrantRead,
    status_code=status.HTTP_201_CREATED,
    responses=ERROR_RESPONSES,
)
def create_delegation(
    payload: DelegationGrantCreate,
    principal: IssuePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> DelegationGrant:
    scope = OrganizationScope(context)
    # A grant for a session in another organization (or no session at all)
    # must not be creatable: the grant itself is organization-scoped, but
    # without this check it could still reference a foreign session id and
    # appear in that session's own grant list.
    if agent_sessions_service.get_session(db, scope, payload.session_id) is None:
        raise _session_not_found(payload.session_id)
    created = agent_sessions_service.create_grant(
        db,
        scope,
        session_id=payload.session_id,
        actions=payload.actions,
        resources=payload.resources,
        data_classes=payload.data_classes,
        valid_from=payload.valid_from,
        valid_until=payload.valid_until,
    )
    audit_service.record_for_principal(
        db,
        scope,
        principal,
        action=AuditAction.PERMISSION_CHANGE,
        target_type="delegation_grant",
        target_id=created.id,
        reason="delegation grant issued",
        change_summary={
            "session_id": str(payload.session_id),
            "actions": ",".join(sorted(payload.actions)),
            "resource_count": len(payload.resources),
            "data_classes": ",".join(sorted(payload.data_classes)),
            "valid_until": payload.valid_until.isoformat(),
        },
    )
    return created


@router.post(
    "/delegations/{grant_id}/revoke",
    response_model=DelegationGrantRead,
    responses=ERROR_RESPONSES,
)
def revoke_delegation(
    grant_id: uuid.UUID,
    principal: IssuePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> DelegationGrant:
    scope = OrganizationScope(context)
    row = agent_sessions_service.revoke_grant(db, scope, grant_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"delegation_grant {grant_id} not found"
        )
    audit_service.record_for_principal(
        db,
        scope,
        principal,
        action=AuditAction.PERMISSION_CHANGE,
        target_type="delegation_grant",
        target_id=grant_id,
        reason="delegation grant revoked",
        change_summary={"status": row.status},
    )
    return row


__all__ = ["router"]
