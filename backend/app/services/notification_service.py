"""Notifications/ticketing orchestration (AG-T082; ADR-0001's
`app/services/<module>_service.py`).

`notify_for_approval_request`/`notify_for_finding` build a canonical
`NotificationEvent` from an already-persisted entity (read-only lookups
through the existing `ApprovalRequestRepository`/`FindingRepository` - this
module adds no new coupling into `approval_service`/`investigation_service`
themselves, the same "integrate via a dedicated service reading the
referenced entity" scope boundary this batch's docstring already commits
to) and hand it to whichever `NotificationAdapter` the caller supplies.
`retry_pending_deliveries` is this module's own persistence logic for the
failure/retry path the task's evidence requirement names.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.domain.notifications.adapter import (
    NotificationAdapter,
    NotificationEvent,
    TicketCreateRequest,
    TicketingAdapter,
)
from app.domain.notifications.enums import NotificationDeliveryStatus
from app.domain.notifications.models import NotificationDeliveryRecord, TicketLink
from app.domain.notifications.retry_policy import next_retry_delay_seconds, should_dead_letter
from app.repositories.approval_repository import ApprovalRequestRepository
from app.repositories.investigation_repository import FindingRepository
from app.repositories.notification_repository import (
    NotificationDeliveryRepository,
    TicketLinkRepository,
)

_DEFAULT_MAX_ATTEMPTS = 3


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ReferenceNotFoundError(ValueError):
    """Raised by `notify_for_approval_request`/`notify_for_finding` when
    the referenced entity does not exist in the caller's organization."""


class TicketAlreadyLinkedError(ValueError):
    """Raised by `link_external_ticket` when `incident_id` already has a
    `TicketLink` - linking a second external case to the same incident is
    rejected rather than silently creating a duplicate reference."""


def _record_attempt(
    session: Session,
    scope: OrganizationScope,
    row: NotificationDeliveryRecord,
    adapter: NotificationAdapter,
) -> NotificationDeliveryRecord:
    """Attempt (or re-attempt) delivery of `row` via `adapter`, and update
    its status/attempt bookkeeping accordingly. Shared by `notify` (the
    first attempt) and `retry_pending_deliveries` (every later one) so the
    outcome-handling logic - success, retryable failure, or dead-letter -
    exists in exactly one place."""
    event = NotificationEvent(
        event_type=row.event_type,
        subject=row.subject,
        body=row.body,
        reference_type=row.reference_type,
        reference_id=row.reference_id,
    )
    result = adapter.send(event)
    row.attempt_count += 1

    if result.delivered:
        row.status = NotificationDeliveryStatus.SENT.value
        row.delivered_at = _utcnow()
        row.next_attempt_at = None
        row.last_error = None
    else:
        row.last_error = result.error
        if should_dead_letter(row.attempt_count, row.max_attempts):
            row.status = NotificationDeliveryStatus.DEAD_LETTER.value
            row.next_attempt_at = None
        else:
            row.status = NotificationDeliveryStatus.FAILED.value
            delay = next_retry_delay_seconds(row.attempt_count)
            row.next_attempt_at = _utcnow() + timedelta(seconds=delay)

    return NotificationDeliveryRepository(session, scope).save(row)


def notify(
    session: Session,
    scope: OrganizationScope,
    adapter: NotificationAdapter,
    *,
    event_type: str,
    reference_type: str,
    reference_id: uuid.UUID,
    channel: str,
    subject: str,
    body: str,
    max_attempts: int = _DEFAULT_MAX_ATTEMPTS,
) -> NotificationDeliveryRecord:
    """Create a delivery record and make its first delivery attempt
    immediately (standing in for a queued job the same way `investigation_
    service.process_export_job` runs its export inline - `workers/` has no
    database access wired yet, see that module's docstring for the same
    documented gap)."""
    repo = NotificationDeliveryRepository(session, scope)
    row = repo.add(
        NotificationDeliveryRecord(
            event_type=event_type,
            reference_type=reference_type,
            reference_id=reference_id,
            channel=channel,
            subject=subject,
            body=body,
            status=NotificationDeliveryStatus.PENDING.value,
            attempt_count=0,
            max_attempts=max_attempts,
        )
    )
    return _record_attempt(session, scope, row, adapter)


def notify_for_approval_request(
    session: Session,
    scope: OrganizationScope,
    approval_request_id: uuid.UUID,
    adapter: NotificationAdapter,
    *,
    channel: str = "fixture",
) -> NotificationDeliveryRecord:
    request = ApprovalRequestRepository(session, scope).get(approval_request_id)
    if request is None:
        raise ReferenceNotFoundError(f"approval request {approval_request_id} not found")
    return notify(
        session,
        scope,
        adapter,
        event_type="approval_requested",
        reference_type="approval_request",
        reference_id=request.id,
        channel=channel,
        subject=f"Approval requested: {request.target}",
        body=(
            f"{request.requested_by} requested approval for {request.target} "
            f"(correlation {request.correlation_id}, status {request.status})."
        ),
    )


def notify_for_finding(
    session: Session,
    scope: OrganizationScope,
    finding_id: uuid.UUID,
    adapter: NotificationAdapter,
    *,
    channel: str = "fixture",
) -> NotificationDeliveryRecord:
    finding = FindingRepository(session, scope).get(finding_id)
    if finding is None:
        raise ReferenceNotFoundError(f"finding {finding_id} not found")
    return notify(
        session,
        scope,
        adapter,
        event_type="finding_opened",
        reference_type="finding",
        reference_id=finding.id,
        channel=channel,
        subject=f"[{finding.severity}] {finding.title}",
        body=finding.summary,
    )


def list_deliveries_for_reference(
    session: Session, scope: OrganizationScope, *, reference_type: str, reference_id: uuid.UUID
) -> list[NotificationDeliveryRecord]:
    return NotificationDeliveryRepository(session, scope).list_for_reference(
        reference_type, reference_id
    )


def retry_pending_deliveries(
    session: Session,
    scope: OrganizationScope,
    adapter: NotificationAdapter,
    *,
    now: datetime | None = None,
) -> list[NotificationDeliveryRecord]:
    """Re-attempt every `FAILED` delivery whose `next_attempt_at` has
    arrived. Standing in for what a scheduled worker job would do in
    production - a synchronous "run the retry queue now" call, the same
    posture `investigation_service.run_assurance_suite` already takes for
    a job `workers/` cannot yet run itself."""
    effective_now = now if now is not None else _utcnow()
    repo = NotificationDeliveryRepository(session, scope)
    due = repo.list_pending_for_retry(effective_now)
    return [_record_attempt(session, scope, row, adapter) for row in due]


def link_external_ticket(
    session: Session,
    scope: OrganizationScope,
    incident_id: uuid.UUID,
    adapter: TicketingAdapter,
    *,
    ticket_system: str,
    summary: str,
) -> TicketLink:
    repo = TicketLinkRepository(session, scope)
    existing = repo.get_for_incident(incident_id)
    if existing is not None:
        raise TicketAlreadyLinkedError(f"incident {incident_id} is already linked to a ticket")

    result = adapter.create_ticket(TicketCreateRequest(incident_id=incident_id, summary=summary))
    return repo.add(
        TicketLink(
            incident_id=incident_id,
            ticket_system=ticket_system,
            external_ticket_id=result.external_ticket_id,
            external_url=result.external_url,
        )
    )


def get_ticket_link_for_incident(
    session: Session, scope: OrganizationScope, incident_id: uuid.UUID
) -> TicketLink | None:
    return TicketLinkRepository(session, scope).get_for_incident(incident_id)


__all__ = [
    "ReferenceNotFoundError",
    "TicketAlreadyLinkedError",
    "get_ticket_link_for_incident",
    "link_external_ticket",
    "list_deliveries_for_reference",
    "notify",
    "notify_for_approval_request",
    "notify_for_finding",
    "retry_pending_deliveries",
]
