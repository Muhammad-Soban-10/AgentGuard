"""Notifications/ticketing API routes (AG-T082; ADR-0001: routers stay
thin, one service-method call per endpoint).

Every endpoint here is gated on `Permission.CONNECTOR_ADMIN` -
`app/security/permissions.py`'s own docstring names "connector admin" as
one of AG-T007's five permission categories and only the `admin` role
holds it. Triggering a notification, retrying the delivery queue, and
linking an external ticket are all connector-administration actions
(configuring/operating the notification/ticketing integration), not
general read/investigate/approve work, so `Permission.READ`/`APPROVAL`
would not fit here the way `Permission.CONNECTOR_ADMIN` does.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipalDep, OrganizationContextDep
from app.connectors.notifications.fixture_adapter import (
    FixtureNotificationAdapter,
    FixtureTicketingAdapter,
)
from app.core.db import get_db
from app.core.org_scope import OrganizationScope
from app.domain.notifications.adapter import NotificationAdapter, TicketingAdapter
from app.domain.notifications.models import NotificationDeliveryRecord, TicketLink
from app.schemas.notifications import (
    NotificationDeliveryRecordRead,
    TicketLinkCreateRequest,
    TicketLinkRead,
)
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services import notification_service
from app.services.notification_service import ReferenceNotFoundError, TicketAlreadyLinkedError

router = APIRouter(prefix="/notifications", tags=["notifications"])

DbDep = Annotated[Session, Depends(get_db)]
ConnectorAdminPrincipalDep = Annotated[
    CurrentPrincipalDep, Depends(require_permission(Permission.CONNECTOR_ADMIN))
]

# Process-lifetime fixture adapter singletons (AG-T082: "notifications and
# ticketing fixture"). Exposed as overridable FastAPI dependencies - the
# same shape `get_db` already establishes - so a test can substitute a
# `FixtureNotificationAdapter` configured to simulate specific failures
# without patching module state directly. A real provider (email, Slack,
# PagerDuty, Jira, ...) would be selected here instead, behind the same
# `NotificationAdapter`/`TicketingAdapter` contract - `notification_
# service` would not need to change at all.
_notification_adapter = FixtureNotificationAdapter()
_ticketing_adapter = FixtureTicketingAdapter()


def get_notification_adapter() -> NotificationAdapter:
    return _notification_adapter


def get_ticketing_adapter() -> TicketingAdapter:
    return _ticketing_adapter


NotificationAdapterDep = Annotated[NotificationAdapter, Depends(get_notification_adapter)]
TicketingAdapterDep = Annotated[TicketingAdapter, Depends(get_ticketing_adapter)]


@router.post(
    "/approval-requests/{approval_request_id}/notify",
    response_model=NotificationDeliveryRecordRead,
    status_code=status.HTTP_201_CREATED,
)
def notify_for_approval_request(
    approval_request_id: uuid.UUID,
    _principal: ConnectorAdminPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    adapter: NotificationAdapterDep,
) -> NotificationDeliveryRecord:
    try:
        return notification_service.notify_for_approval_request(
            db, OrganizationScope(context), approval_request_id, adapter
        )
    except ReferenceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/findings/{finding_id}/notify",
    response_model=NotificationDeliveryRecordRead,
    status_code=status.HTTP_201_CREATED,
)
def notify_for_finding(
    finding_id: uuid.UUID,
    _principal: ConnectorAdminPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    adapter: NotificationAdapterDep,
) -> NotificationDeliveryRecord:
    try:
        return notification_service.notify_for_finding(
            db, OrganizationScope(context), finding_id, adapter
        )
    except ReferenceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/recent", response_model=list[NotificationDeliveryRecordRead])
def recent_deliveries(
    _principal: ConnectorAdminPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> list[NotificationDeliveryRecord]:
    query = OrganizationScope(context).query(NotificationDeliveryRecord)
    return list(db.scalars(query.order_by(NotificationDeliveryRecord.created_at.desc()).limit(8)))


@router.get("/deliveries", response_model=list[NotificationDeliveryRecordRead])
def list_deliveries(
    reference_type: str,
    reference_id: uuid.UUID,
    _principal: ConnectorAdminPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> list[NotificationDeliveryRecord]:
    return notification_service.list_deliveries_for_reference(
        db, OrganizationScope(context), reference_type=reference_type, reference_id=reference_id
    )


@router.post("/retry-pending", response_model=list[NotificationDeliveryRecordRead])
def retry_pending_deliveries(
    _principal: ConnectorAdminPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    adapter: NotificationAdapterDep,
) -> list[NotificationDeliveryRecord]:
    return notification_service.retry_pending_deliveries(db, OrganizationScope(context), adapter)


@router.post(
    "/incidents/{incident_id}/ticket",
    response_model=TicketLinkRead,
    status_code=status.HTTP_201_CREATED,
)
def link_external_ticket(
    incident_id: uuid.UUID,
    payload: TicketLinkCreateRequest,
    _principal: ConnectorAdminPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    adapter: TicketingAdapterDep,
) -> TicketLink:
    try:
        return notification_service.link_external_ticket(
            db,
            OrganizationScope(context),
            incident_id,
            adapter,
            ticket_system=payload.ticket_system,
            summary=payload.summary,
        )
    except TicketAlreadyLinkedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("/incidents/{incident_id}/ticket", response_model=TicketLinkRead)
def get_ticket_link(
    incident_id: uuid.UUID,
    _principal: ConnectorAdminPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> TicketLink:
    link = notification_service.get_ticket_link_for_incident(
        db, OrganizationScope(context), incident_id
    )
    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"incident {incident_id} has no linked ticket",
        )
    return link
