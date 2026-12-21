"""Execution trace / gateway-decision API (spec §5.4 `/traces`, §6.2 "live
gateway decisions" and "agent session trace"; ADR-0001: thin routers).

Gateway events were persisted from AG-T032 onward but never queryable over
HTTP, which left two of §6.2's required views with no data source and §5.4's
`/traces` endpoint group unimplemented.

Payloads are **not** returned by the list endpoint. A gateway event's
payload is where prompt, context and tool-argument content lives, so the
list view exposes only correlation/session/action identifiers, the event
type and its trust zone - enough to build a timeline and drill in. Fetching
one event's payload is a separate, `AUDIT_READ`-gated call, and it is itself
recorded as evidence access (§8.5).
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
from app.core.pagination import Page, PageParamsDep, build_page, paginate
from app.domain.audit.enums import AuditAction
from app.domain.gateway_events.contract import PublishedEvent
from app.repositories.gateway_events_repository import GatewayEventRepository
from app.schemas.traces import GatewayEventDetailRead, GatewayEventRead
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services import audit_service, gateway_events_service

router = APIRouter(prefix="/traces", tags=["traces"])

DbDep = Annotated[Session, Depends(get_db)]
ReadPrincipalDep = Annotated[CurrentPrincipalDep, Depends(require_permission(Permission.READ))]
PayloadPrincipalDep = Annotated[
    CurrentPrincipalDep, Depends(require_permission(Permission.AUDIT_READ))
]


def _not_found(event_id: uuid.UUID) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"gateway_event {event_id} not found"
    )


@router.get("/events", response_model=Page[GatewayEventRead], responses=ERROR_RESPONSES)
def list_gateway_events(
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
    correlation_id: Annotated[str | None, Query(max_length=128)] = None,
    session_id: Annotated[str | None, Query(max_length=128)] = None,
    event_type: Annotated[str | None, Query(max_length=32)] = None,
) -> Page[GatewayEventRead]:
    """The "live gateway decisions" feed and, filtered by `session_id`, the
    "agent session trace" view."""
    scope = OrganizationScope(context)
    repo = GatewayEventRepository(db, scope)
    query = repo.scope.query(repo.model)
    model = repo.model
    if correlation_id is not None:
        query = query.where(model.correlation_id == correlation_id)
    if session_id is not None:
        query = query.where(model.session_id == session_id)
    if event_type is not None:
        query = query.where(model.event_type == event_type)
    rows, total = paginate(db, query, model, params)
    return build_page([GatewayEventRead.model_validate(row) for row in rows], total, params)


@router.get("/events/{event_id}", response_model=GatewayEventDetailRead, responses=ERROR_RESPONSES)
def get_gateway_event(
    event_id: uuid.UUID,
    principal: PayloadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> GatewayEventDetailRead:
    """One event including its payload.

    Gated on `AUDIT_READ` and audited as `EVIDENCE_ACCESS`: §8.5 requires
    evidence access itself to be auditable, and a gateway event's payload is
    evidence. Reading it is a privileged act, not an ordinary list read.
    """
    scope = OrganizationScope(context)
    row = gateway_events_service.get_gateway_event(db, scope, event_id)
    if row is None:
        raise _not_found(event_id)
    audit_service.record_for_principal(
        db,
        scope,
        principal,
        action=AuditAction.EVIDENCE_ACCESS,
        target_type="gateway_event",
        target_id=event_id,
        reason="gateway event payload read",
        change_summary={"event_type": row.event_type, "correlation_id": row.correlation_id},
    )
    return GatewayEventDetailRead.model_validate(row)


@router.get(
    "/events/{event_id}/published", response_model=PublishedEvent, responses=ERROR_RESPONSES
)
def get_published_event(
    event_id: uuid.UUID,
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> PublishedEvent:
    """The same event rendered in the §5.7 published contract.

    Needs only `READ`, unlike the detail endpoint above, precisely because
    the published contract carries a safe summary and a payload digest
    rather than the payload - which is the whole point of having a separate
    published shape.
    """
    row = gateway_events_service.get_gateway_event(db, OrganizationScope(context), event_id)
    if row is None:
        raise _not_found(event_id)
    return gateway_events_service.to_published_event(row)


__all__ = ["router"]
