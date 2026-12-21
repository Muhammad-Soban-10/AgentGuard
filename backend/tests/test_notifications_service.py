"""AG-T082 evidence (service layer): notifying for a referenced approval
request/finding, the failure/retry/dead-letter delivery lifecycle, and
ticket linking - against a real (SQLite) database session, not mocks.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from app.connectors.notifications.fixture_adapter import (
    FixtureNotificationAdapter,
    FixtureTicketingAdapter,
)
from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.approval.enums import ApprovalStatus
from app.domain.approval.models import ApprovalRequest
from app.domain.investigation.enums import FindingCategory, FindingSeverity
from app.domain.notifications.enums import NotificationDeliveryStatus
from app.repositories.approval_repository import ApprovalRequestRepository
from app.services.investigation_service import record_finding
from app.services.notification_service import (
    ReferenceNotFoundError,
    TicketAlreadyLinkedError,
    get_ticket_link_for_incident,
    link_external_ticket,
    list_deliveries_for_reference,
    notify_for_approval_request,
    notify_for_finding,
    retry_pending_deliveries,
)


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def _approval_request(session: Session, scope: OrganizationScope) -> ApprovalRequest:
    return ApprovalRequestRepository(session, scope).add(
        ApprovalRequest(
            tool_registry_entry_id=uuid.uuid4(),
            correlation_id=f"corr-{uuid.uuid4()}",
            target="filesystem.delete",
            arguments_digest="a" * 64,
            requested_by="agent-1",
            status=ApprovalStatus.PENDING.value,
            risk_summary={"action": "approval"},
            required_approvals=1,
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
    )


def test_notify_for_approval_request_builds_a_pending_then_sent_record(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    request = _approval_request(sqlite_session, scope)
    adapter = FixtureNotificationAdapter()

    record = notify_for_approval_request(sqlite_session, scope, request.id, adapter)

    assert record.status == NotificationDeliveryStatus.SENT.value
    assert record.reference_type == "approval_request"
    assert record.reference_id == request.id
    assert record.attempt_count == 1
    assert len(adapter.sent) == 1


def test_notify_for_approval_request_raises_for_an_unknown_id(sqlite_session: Session) -> None:
    with pytest.raises(ReferenceNotFoundError):
        notify_for_approval_request(
            sqlite_session, _scope(), uuid.uuid4(), FixtureNotificationAdapter()
        )


def test_notify_for_finding_builds_a_record_from_the_findings_own_fields(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    finding = record_finding(
        sqlite_session,
        scope,
        category=FindingCategory.OUTPUT_DLP,
        severity=FindingSeverity.HIGH,
        confidence=0.9,
        title="Leaked secret detected",
        summary="synthetic secret found",
        rule_version="1",
        detail_digest=f"digest-{uuid.uuid4()}",
    )
    adapter = FixtureNotificationAdapter()

    record = notify_for_finding(sqlite_session, scope, finding.id, adapter)

    assert record.status == NotificationDeliveryStatus.SENT.value
    assert record.reference_type == "finding"
    assert "Leaked secret detected" in record.subject


def test_notify_for_finding_raises_for_an_unknown_id(sqlite_session: Session) -> None:
    with pytest.raises(ReferenceNotFoundError):
        notify_for_finding(sqlite_session, _scope(), uuid.uuid4(), FixtureNotificationAdapter())


def test_a_failed_delivery_is_scheduled_for_retry_with_backoff(sqlite_session: Session) -> None:
    scope = _scope()
    request = _approval_request(sqlite_session, scope)
    adapter = FixtureNotificationAdapter(fail_first_n_attempts={request.id: 5})

    record = notify_for_approval_request(sqlite_session, scope, request.id, adapter)

    assert record.status == NotificationDeliveryStatus.FAILED.value
    assert record.attempt_count == 1
    assert record.last_error is not None
    assert record.next_attempt_at is not None


def test_a_delivery_becomes_dead_letter_after_max_attempts_are_exhausted(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    request = _approval_request(sqlite_session, scope)
    # max_attempts defaults to 3; fail every attempt so it exhausts.
    adapter = FixtureNotificationAdapter(fail_first_n_attempts={request.id: 99})

    record = notify_for_approval_request(sqlite_session, scope, request.id, adapter)
    assert record.status == NotificationDeliveryStatus.FAILED.value

    now = datetime.now(UTC) + timedelta(hours=1)
    [record] = retry_pending_deliveries(sqlite_session, scope, adapter, now=now)
    assert record.status == NotificationDeliveryStatus.FAILED.value
    assert record.attempt_count == 2

    [record] = retry_pending_deliveries(sqlite_session, scope, adapter, now=now)
    assert record.status == NotificationDeliveryStatus.DEAD_LETTER.value
    assert record.attempt_count == 3
    assert record.next_attempt_at is None


def test_retry_pending_deliveries_eventually_succeeds_and_stops_being_due(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    request = _approval_request(sqlite_session, scope)
    adapter = FixtureNotificationAdapter(fail_first_n_attempts={request.id: 1})

    first = notify_for_approval_request(sqlite_session, scope, request.id, adapter)
    assert first.status == NotificationDeliveryStatus.FAILED.value

    now = datetime.now(UTC) + timedelta(hours=1)
    retried = retry_pending_deliveries(sqlite_session, scope, adapter, now=now)
    assert len(retried) == 1
    assert retried[0].status == NotificationDeliveryStatus.SENT.value

    # Nothing left due for retry now that it succeeded.
    assert retry_pending_deliveries(sqlite_session, scope, adapter, now=now) == []


def test_retry_pending_deliveries_skips_deliveries_not_yet_due(sqlite_session: Session) -> None:
    scope = _scope()
    request = _approval_request(sqlite_session, scope)
    adapter = FixtureNotificationAdapter(fail_first_n_attempts={request.id: 5})
    notify_for_approval_request(sqlite_session, scope, request.id, adapter)

    # `now` is still before the scheduled next_attempt_at (30s out), so
    # nothing is due yet.
    immediately = retry_pending_deliveries(sqlite_session, scope, adapter, now=datetime.now(UTC))
    assert immediately == []


def test_list_deliveries_for_reference_returns_every_attempt_series_for_that_entity(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    request = _approval_request(sqlite_session, scope)
    adapter = FixtureNotificationAdapter()
    notify_for_approval_request(sqlite_session, scope, request.id, adapter)

    deliveries = list_deliveries_for_reference(
        sqlite_session, scope, reference_type="approval_request", reference_id=request.id
    )

    assert len(deliveries) == 1


def test_link_external_ticket_persists_the_adapters_result(sqlite_session: Session) -> None:
    scope = _scope()
    incident_id = uuid.uuid4()
    adapter = FixtureTicketingAdapter()

    link = link_external_ticket(
        sqlite_session, scope, incident_id, adapter, ticket_system="fixture-tracker", summary="s"
    )

    assert link.incident_id == incident_id
    assert link.external_ticket_id.startswith("FIX-")
    reloaded = get_ticket_link_for_incident(sqlite_session, scope, incident_id)
    assert reloaded is not None
    assert reloaded.id == link.id


def test_link_external_ticket_twice_for_the_same_incident_raises(sqlite_session: Session) -> None:
    scope = _scope()
    incident_id = uuid.uuid4()
    adapter = FixtureTicketingAdapter()
    link_external_ticket(
        sqlite_session, scope, incident_id, adapter, ticket_system="fixture-tracker", summary="s"
    )

    with pytest.raises(TicketAlreadyLinkedError):
        link_external_ticket(
            sqlite_session,
            scope,
            incident_id,
            adapter,
            ticket_system="fixture-tracker",
            summary="s2",
        )


def test_get_ticket_link_for_incident_is_none_when_never_linked(sqlite_session: Session) -> None:
    assert get_ticket_link_for_incident(sqlite_session, _scope(), uuid.uuid4()) is None
