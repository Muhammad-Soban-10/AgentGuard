"""Evidence for the HTTP surfaces spec §5.4 names that previously existed
only as Python service functions: `/agent-sessions`, `/delegations`,
`/memory-security/*` and `/traces`.

`KNOWN_LIMITATIONS.md` §4 recorded three of these as "service-layer only,
no HTTP surface"; §5 recorded that a denied memory access left no queryable
audit trail. These tests are what those entries are replaced by.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.org_scope import OrganizationContext, OrganizationScope
from app.main import app
from app.services import gateway_events_service

ORG_ID = "11111111-1111-4111-8111-111111111111"
OTHER_ORG_ID = "22222222-2222-4222-8222-222222222222"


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


def _headers(
    issue_token: Callable[..., str], *, roles: list[str], organization_id: str = ORG_ID
) -> dict[str, str]:
    return {"Authorization": f"Bearer {issue_token(roles=roles, organization_id=organization_id)}"}


def _instant(value: str) -> datetime:
    """Parse an API timestamp to a comparable UTC instant, treating a naive
    value as UTC (which is what every timestamp in this system is)."""
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _create_session(client: TestClient, headers: dict[str, str], *, task: str = "triage") -> str:
    response = client.post(
        "/api/v1/agent-sessions",
        json={
            "agent_id": str(uuid.uuid4()),
            "subject": "user-1",
            "task": task,
            "purpose": "handle inbound tickets",
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


# --- agent sessions ---------------------------------------------------------


def test_agent_session_lifecycle_over_http(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    admin = _headers(issue_token, roles=["admin"])
    session_id = _create_session(client, admin)

    fetched = client.get(f"/api/v1/agent-sessions/{session_id}", headers=admin)
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "active"

    revoked = client.post(f"/api/v1/agent-sessions/{session_id}/revoke", headers=admin)
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"
    assert revoked.json()["revoked_at"] is not None


def test_revoking_a_session_is_idempotent_over_http(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """A retried request, or two operators acting at once, must not
    un-revoke or move the revocation time."""
    admin = _headers(issue_token, roles=["admin"])
    session_id = _create_session(client, admin)

    first = client.post(f"/api/v1/agent-sessions/{session_id}/revoke", headers=admin).json()
    second = client.post(f"/api/v1/agent-sessions/{session_id}/revoke", headers=admin).json()

    # Compared as instants, not strings: SQLite (used by these tests) does
    # not persist a timezone, so the first response serializes the in-memory
    # tz-aware value while the second serializes the naive value read back.
    # Postgres' `timestamptz` keeps both aware; the property under test is
    # that the moment of revocation did not move.
    assert _instant(first["revoked_at"]) == _instant(second["revoked_at"])


def test_issuing_a_session_requires_action_execution_permission(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        "/api/v1/agent-sessions",
        json={
            "agent_id": str(uuid.uuid4()),
            "subject": "user-1",
            "task": "t",
            "purpose": "p",
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
        headers=_headers(issue_token, roles=["analyst"]),
    )
    assert response.status_code == 403


def test_a_session_is_not_visible_to_another_organization(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    session_id = _create_session(client, _headers(issue_token, roles=["admin"]))

    other = _headers(issue_token, roles=["admin"], organization_id=OTHER_ORG_ID)
    assert client.get(f"/api/v1/agent-sessions/{session_id}", headers=other).status_code == 404
    assert client.get("/api/v1/agent-sessions", headers=other).json()["total"] == 0


# --- delegations ------------------------------------------------------------


def test_a_delegation_grant_cannot_reference_another_organizations_session(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """Without this check the grant row would be correctly scoped but would
    still appear in the foreign session's own grant list."""
    session_id = _create_session(client, _headers(issue_token, roles=["admin"]))
    now = datetime.now(UTC)

    response = client.post(
        "/api/v1/delegations",
        json={
            "session_id": session_id,
            "actions": ["read_status"],
            "resources": [],
            "data_classes": [],
            "valid_from": now.isoformat(),
            "valid_until": (now + timedelta(minutes=30)).isoformat(),
        },
        headers=_headers(issue_token, roles=["admin"], organization_id=OTHER_ORG_ID),
    )
    assert response.status_code == 404


def test_a_grant_whose_window_ends_before_it_starts_is_rejected(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    admin = _headers(issue_token, roles=["admin"])
    session_id = _create_session(client, admin)
    now = datetime.now(UTC)

    response = client.post(
        "/api/v1/delegations",
        json={
            "session_id": session_id,
            "actions": ["read_status"],
            "resources": [],
            "data_classes": [],
            "valid_from": now.isoformat(),
            "valid_until": (now - timedelta(minutes=1)).isoformat(),
        },
        headers=admin,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_effective_scope_reflects_grants_and_collapses_after_revocation(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """AG-T049's effective scope, over HTTP: a granted action appears, and
    revoking the grant removes it on the very next read - no cache."""
    admin = _headers(issue_token, roles=["admin"])
    session_id = _create_session(client, admin)
    now = datetime.now(UTC)

    grant = client.post(
        "/api/v1/delegations",
        json={
            "session_id": session_id,
            "actions": ["read_status", "list_tickets"],
            "resources": ["svc://tickets"],
            "data_classes": ["internal"],
            "valid_from": (now - timedelta(minutes=1)).isoformat(),
            "valid_until": (now + timedelta(minutes=30)).isoformat(),
        },
        headers=admin,
    )
    assert grant.status_code == 201, grant.text

    scope = client.get(f"/api/v1/agent-sessions/{session_id}/effective-scope", headers=admin).json()
    assert scope["actions"] == ["list_tickets", "read_status"]

    revoked = client.post(f"/api/v1/delegations/{grant.json()['id']}/revoke", headers=admin)
    assert revoked.status_code == 200

    after = client.get(f"/api/v1/agent-sessions/{session_id}/effective-scope", headers=admin).json()
    assert after["actions"] == []


def test_delegations_can_be_filtered_to_one_session(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    admin = _headers(issue_token, roles=["admin"])
    first_session = _create_session(client, admin, task="first")
    second_session = _create_session(client, admin, task="second")
    now = datetime.now(UTC)

    for session_id in (first_session, second_session):
        client.post(
            "/api/v1/delegations",
            json={
                "session_id": session_id,
                "actions": ["read_status"],
                "resources": [],
                "data_classes": [],
                "valid_from": now.isoformat(),
                "valid_until": (now + timedelta(minutes=30)).isoformat(),
            },
            headers=admin,
        )

    filtered = client.get(f"/api/v1/delegations?session_id={first_session}", headers=admin).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["session_id"] == first_session


# --- memory security --------------------------------------------------------


def _create_compartment(client: TestClient, headers: dict[str, str], *, task_id: str) -> str:
    response = client.post(
        "/api/v1/memory-security/compartments",
        json={
            "memory_store_registry_entry_id": str(uuid.uuid4()),
            "tier": "short_term",
            "task_id": task_id,
            "owner": "team-a@example.test",
            "name": f"compartment-{task_id}",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def test_memory_write_and_read_record_provenance_without_storing_content(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    admin = _headers(issue_token, roles=["admin"])
    compartment_id = _create_compartment(client, admin, task_id="task-1")

    written = client.post(
        "/api/v1/memory-security/write",
        json={
            "compartment_id": compartment_id,
            "requesting_task_id": "task-1",
            "agent_id": str(uuid.uuid4()),
            "session_id": str(uuid.uuid4()),
            "purpose": "remember the ticket summary",
            "content": "the customer reported a login failure",
            "source_trust_state": "trusted",
            "has_signature": True,
        },
        headers=admin,
    )
    assert written.status_code == 200, written.text
    body = written.json()
    assert body["record"]["operation"] == "write"
    assert len(body["record"]["content_digest"]) == 64
    # Content is hashed and scanned, then discarded - never echoed back.
    assert "login failure" not in written.text

    provenance = client.get(
        f"/api/v1/memory-security/compartments/{compartment_id}/provenance", headers=admin
    ).json()
    assert provenance["total"] == 1


def test_a_cross_task_memory_access_is_denied_and_recorded_in_the_audit_trail(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """Closes `KNOWN_LIMITATIONS.md` §5: a refused access used to raise and
    leave nothing behind, so there was no queryable "who tried to reach what
    and was refused" history."""
    admin = _headers(issue_token, roles=["admin"])
    compartment_id = _create_compartment(client, admin, task_id="task-owner")

    denied = client.post(
        "/api/v1/memory-security/read",
        json={
            "compartment_id": compartment_id,
            "requesting_task_id": "task-intruder",
            "agent_id": str(uuid.uuid4()),
            "session_id": str(uuid.uuid4()),
            "purpose": "peek",
            "content": "x",
        },
        headers=admin,
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "permission_denied"

    records = client.get(
        "/api/v1/audit/records?action=evidence_access&result=denied", headers=admin
    ).json()
    assert records["total"] == 1
    entry = records["items"][0]
    assert entry["target_type"] == "memory_compartment"
    assert entry["target_id"] == compartment_id
    assert entry["change_summary"]["requesting_task_id"] == "task-intruder"
    assert entry["change_summary"]["operation"] == "read"


def test_agent_messages_can_be_recorded_and_filtered_by_task(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    admin = _headers(issue_token, roles=["admin"])
    session_id = str(uuid.uuid4())

    created = client.post(
        "/api/v1/memory-security/messages",
        json={
            "sender_agent_id": str(uuid.uuid4()),
            "receiver_agent_id": str(uuid.uuid4()),
            "task_id": "task-x",
            "session_id": session_id,
            "data_classes": ["internal"],
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text

    listed = client.get("/api/v1/memory-security/messages?task_id=task-x", headers=admin).json()
    assert listed["total"] == 1
    assert (
        client.get("/api/v1/memory-security/messages?task_id=task-y", headers=admin).json()["total"]
        == 0
    )


# --- traces -----------------------------------------------------------------


def _record_event(session: Session, *, correlation_id: str, session_id: str) -> uuid.UUID:
    scope = OrganizationScope(OrganizationContext(uuid.UUID(ORG_ID)))
    record, _outbox, _created = gateway_events_service.record_gateway_event(
        session,
        scope,
        correlation_id=correlation_id,
        session_id=session_id,
        action_id=f"act-{uuid.uuid4()}",
        event_type="prompt",
        payload={"prompt": "secret content", "trust_zone": "user"},
    )
    session.flush()
    return record.id


def test_the_trace_list_never_returns_event_payloads(
    client: TestClient, issue_token: Callable[..., str], sqlite_session: Session
) -> None:
    """A gateway event's payload is where prompt content lives. The list
    view is the "live gateway decisions" feed and must not carry it."""
    _record_event(sqlite_session, correlation_id="corr-1", session_id="sess-1")

    body = client.get(
        "/api/v1/traces/events", headers=_headers(issue_token, roles=["analyst"])
    ).json()

    assert body["total"] == 1
    assert "payload" not in body["items"][0]
    assert "secret content" not in str(body)


def test_traces_can_be_filtered_to_one_session(
    client: TestClient, issue_token: Callable[..., str], sqlite_session: Session
) -> None:
    _record_event(sqlite_session, correlation_id="corr-a", session_id="sess-a")
    _record_event(sqlite_session, correlation_id="corr-b", session_id="sess-b")

    headers = _headers(issue_token, roles=["analyst"])
    filtered = client.get("/api/v1/traces/events?session_id=sess-a", headers=headers).json()

    assert filtered["total"] == 1
    assert filtered["items"][0]["correlation_id"] == "corr-a"


def test_reading_one_events_payload_requires_audit_read_and_is_itself_audited(
    client: TestClient, issue_token: Callable[..., str], sqlite_session: Session
) -> None:
    """§8.5 requires evidence access to be auditable, and a gateway event's
    payload is evidence."""
    event_id = _record_event(sqlite_session, correlation_id="corr-1", session_id="sess-1")

    analyst = _headers(issue_token, roles=["analyst"])
    assert client.get(f"/api/v1/traces/events/{event_id}", headers=analyst).status_code == 403

    auditor = _headers(issue_token, roles=["auditor"])
    detail = client.get(f"/api/v1/traces/events/{event_id}", headers=auditor)
    assert detail.status_code == 200
    assert detail.json()["payload"]["prompt"] == "secret content"

    records = client.get("/api/v1/audit/records?action=evidence_access", headers=auditor).json()
    assert any(row["target_id"] == str(event_id) for row in records["items"])


def test_the_published_projection_of_an_event_carries_no_payload(
    client: TestClient, issue_token: Callable[..., str], sqlite_session: Session
) -> None:
    """Needs only READ, unlike the detail endpoint - which is exactly why
    the §5.7 published shape exists separately from the stored row."""
    event_id = _record_event(sqlite_session, correlation_id="corr-1", session_id="sess-1")

    response = client.get(
        f"/api/v1/traces/events/{event_id}/published",
        headers=_headers(issue_token, roles=["analyst"]),
    )

    assert response.status_code == 200
    assert "secret content" not in response.text
    body = response.json()
    assert body["source_project"] == "agentguard"
    assert body["schema_version"] == 1
    assert body["data"]["payload_digest"]
