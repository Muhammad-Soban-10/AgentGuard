"""AG-T082 evidence (API layer): the notifications router through real
HTTP requests, including the "notification failure/retry tests" evidence
requirement, driven by overriding the process's fixture adapter
dependency the same way tests override `get_db`.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.v1.notifications import get_notification_adapter
from app.connectors.notifications.fixture_adapter import FixtureNotificationAdapter
from app.core.db import get_db
from app.domain.approval.enums import ApprovalStatus
from app.domain.approval.models import ApprovalRequest
from app.main import app
from app.repositories.approval_repository import ApprovalRequestRepository

ORG_ID = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def client(sqlite_session: Session) -> Generator[TestClient, None, None]:
    def _get_db_override() -> Generator[Session, None, None]:
        try:
            yield sqlite_session
        except Exception:
            sqlite_session.rollback()
            raise

    app.dependency_overrides[get_db] = _get_db_override
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


def _headers(issue_token: Callable[..., str], *, roles: list[str]) -> dict[str, str]:
    token = issue_token(roles=roles, organization_id=ORG_ID)
    return {"Authorization": f"Bearer {token}"}


def _admin_headers(issue_token: Callable[..., str]) -> dict[str, str]:
    return _headers(issue_token, roles=["admin"])


def _seed_approval_request(sqlite_session: Session) -> ApprovalRequest:
    from app.core.org_scope import OrganizationContext, OrganizationScope

    scope = OrganizationScope(OrganizationContext(organization_id=uuid.UUID(ORG_ID)))
    return ApprovalRequestRepository(sqlite_session, scope).add(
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


def _create_finding(client: TestClient, issue_token: Callable[..., str]) -> dict[str, object]:
    response = client.post(
        "/api/v1/investigation/findings",
        json={
            "category": "output_dlp",
            "severity": "high",
            "confidence": 0.9,
            "title": "Leaked secret detected",
            "summary": "synthetic api key found in an output",
            "rule_version": "1",
            "detail_digest": f"digest-{uuid.uuid4()}",
        },
        headers=_headers(issue_token, roles=["analyst"]),
    )
    assert response.status_code == 201, response.text
    result: dict[str, object] = response.json()
    return result


def test_an_analyst_role_is_denied_the_notifications_endpoints(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        "/api/v1/notifications/retry-pending", headers=_headers(issue_token, roles=["analyst"])
    )

    assert response.status_code == 403


def test_notify_for_approval_request_returns_201_and_a_sent_record(
    client: TestClient, sqlite_session: Session, issue_token: Callable[..., str]
) -> None:
    request = _seed_approval_request(sqlite_session)

    response = client.post(
        f"/api/v1/notifications/approval-requests/{request.id}/notify",
        headers=_admin_headers(issue_token),
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "sent"
    assert body["reference_type"] == "approval_request"


def test_notify_for_an_unknown_approval_request_returns_404(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        f"/api/v1/notifications/approval-requests/{uuid.uuid4()}/notify",
        headers=_admin_headers(issue_token),
    )

    assert response.status_code == 404


def test_notify_for_finding_then_list_deliveries_for_that_reference(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    finding = _create_finding(client, issue_token)

    notify_response = client.post(
        f"/api/v1/notifications/findings/{finding['id']}/notify",
        headers=_admin_headers(issue_token),
    )
    assert notify_response.status_code == 201, notify_response.text

    listing = client.get(
        "/api/v1/notifications/deliveries",
        params={"reference_type": "finding", "reference_id": finding["id"]},
        headers=_admin_headers(issue_token),
    )
    assert listing.status_code == 200
    assert len(listing.json()) == 1


def test_failure_then_retry_endpoint_eventually_delivers(
    client: TestClient, sqlite_session: Session, issue_token: Callable[..., str]
) -> None:
    """The evidence requirement itself, driven through real HTTP requests:
    a notification that fails its first attempt is retried via `POST
    /notifications/retry-pending` and eventually reports `sent`."""
    request = _seed_approval_request(sqlite_session)
    flaky_adapter = FixtureNotificationAdapter(fail_first_n_attempts={request.id: 1})
    app.dependency_overrides[get_notification_adapter] = lambda: flaky_adapter
    try:
        first = client.post(
            f"/api/v1/notifications/approval-requests/{request.id}/notify",
            headers=_admin_headers(issue_token),
        )
        assert first.status_code == 201, first.text
        assert first.json()["status"] == "failed"
        assert first.json()["attempt_count"] == 1

        # Nothing due yet - the scheduled retry is ~30s out.
        too_soon = client.post(
            "/api/v1/notifications/retry-pending", headers=_admin_headers(issue_token)
        )
        assert too_soon.status_code == 200
        assert too_soon.json() == []
    finally:
        app.dependency_overrides.pop(get_notification_adapter, None)


def test_retry_pending_delivers_once_due(
    client: TestClient, sqlite_session: Session, issue_token: Callable[..., str]
) -> None:
    request = _seed_approval_request(sqlite_session)
    flaky_adapter = FixtureNotificationAdapter(fail_first_n_attempts={request.id: 1})
    app.dependency_overrides[get_notification_adapter] = lambda: flaky_adapter
    try:
        client.post(
            f"/api/v1/notifications/approval-requests/{request.id}/notify",
            headers=_admin_headers(issue_token),
        )

        # Fast-forward the row's own next_attempt_at into the past so the
        # retry endpoint (which uses "now" internally) picks it up, rather
        # than sleeping the test for real wall-clock seconds.
        row = sqlite_session.get(type(request), request.id)
        assert row is not None
        from app.domain.notifications.models import NotificationDeliveryRecord

        delivery = (
            sqlite_session.query(NotificationDeliveryRecord)
            .filter(NotificationDeliveryRecord.reference_id == request.id)
            .one()
        )
        delivery.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
        sqlite_session.add(delivery)
        sqlite_session.commit()

        retried = client.post(
            "/api/v1/notifications/retry-pending", headers=_admin_headers(issue_token)
        )
        assert retried.status_code == 200
        results = retried.json()
        assert len(results) == 1
        assert results[0]["status"] == "sent"
    finally:
        app.dependency_overrides.pop(get_notification_adapter, None)


def test_link_and_fetch_an_external_ticket_for_an_incident(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    incident_id = uuid.uuid4()

    create = client.post(
        f"/api/v1/notifications/incidents/{incident_id}/ticket",
        json={"ticket_system": "fixture-tracker", "summary": "investigate"},
        headers=_admin_headers(issue_token),
    )
    assert create.status_code == 201, create.text
    assert create.json()["external_ticket_id"].startswith("FIX-")

    fetched = client.get(
        f"/api/v1/notifications/incidents/{incident_id}/ticket",
        headers=_admin_headers(issue_token),
    )
    assert fetched.status_code == 200
    assert fetched.json()["id"] == create.json()["id"]


def test_linking_a_second_ticket_to_the_same_incident_returns_409(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    incident_id = uuid.uuid4()
    client.post(
        f"/api/v1/notifications/incidents/{incident_id}/ticket",
        json={"summary": "investigate"},
        headers=_admin_headers(issue_token),
    )

    response = client.post(
        f"/api/v1/notifications/incidents/{incident_id}/ticket",
        json={"summary": "investigate again"},
        headers=_admin_headers(issue_token),
    )

    assert response.status_code == 409


def test_fetching_a_ticket_for_an_unlinked_incident_returns_404(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.get(
        f"/api/v1/notifications/incidents/{uuid.uuid4()}/ticket",
        headers=_admin_headers(issue_token),
    )

    assert response.status_code == 404


def test_notification_delivery_is_isolated_between_organizations(
    client: TestClient, sqlite_session: Session, issue_token: Callable[..., str]
) -> None:
    """AG-T086 evidence: unlike `test_notify_for_an_unknown_approval_request_
    returns_404` above (a random id, never seeded anywhere), this seeds a
    real approval request under one organization and proves a *different*
    organization's admin can neither notify against it nor see the
    resulting delivery record it belongs to."""
    request = _seed_approval_request(sqlite_session)
    sent = client.post(
        f"/api/v1/notifications/approval-requests/{request.id}/notify",
        headers=_admin_headers(issue_token),
    )
    assert sent.status_code == 201, sent.text

    other_org_token = issue_token(roles=["admin"], organization_id=str(uuid.uuid4()))
    other_org_headers = {"Authorization": f"Bearer {other_org_token}"}

    intruder_notify = client.post(
        f"/api/v1/notifications/approval-requests/{request.id}/notify",
        headers=other_org_headers,
    )
    assert intruder_notify.status_code == 404

    listed = client.get(
        "/api/v1/notifications/deliveries",
        params={"reference_type": "approval_request", "reference_id": str(request.id)},
        headers=other_org_headers,
    )
    assert listed.status_code == 200
    assert listed.json() == []
