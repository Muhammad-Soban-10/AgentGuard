"""AG-T070 evidence (API layer): approval queue/change-preview endpoints
through real HTTP requests - the "approval permission/E2E tests" evidence.
`get_db` is overridden to the `sqlite_session` fixture, same as
`test_registry_api.py`/`test_tool_authorization_api.py`.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.main import app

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


def _create_tool(
    client: TestClient, issue_token: Callable[..., str], *, side_effect_class: str
) -> str:
    response = client.post(
        "/api/v1/registry/tools",
        json={
            "name": f"tool-{uuid.uuid4()}",
            "tool_schema": {"type": "object", "properties": {}},
            "capability_tags": [],
            "side_effect_class": side_effect_class,
        },
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _create_approval_request(
    client: TestClient, issue_token: Callable[..., str], *, tool_id: str
) -> dict[str, object]:
    response = client.post(
        "/api/v1/approvals",
        json={
            "correlation_id": f"corr-{uuid.uuid4()}",
            "subject": "user-1",
            "agent_id": str(uuid.uuid4()),
            "session_id": str(uuid.uuid4()),
            "tool_registry_entry_id": tool_id,
            # A write tool targeting an external destination escalates to
            # `approval` via classification (AG-T057) without carrying
            # `risk:side_effect:destructive`, so it needs exactly one
            # approver - AG-T072's dual control triggers only on an
            # irreversible *destructive* decision specifically (see
            # test_dual_control_api.py for that case).
            "target": "https://api.example.test/transfer",
            "arguments": {},
            "requested_by": "agent-runner",
        },
        headers=_headers(issue_token, roles=["viewer"]),
    )
    assert response.status_code == 201, response.text
    result: dict[str, object] = response.json()
    return result


def test_create_approval_requires_authentication(client: TestClient) -> None:
    response = client.post(
        "/api/v1/approvals",
        json={
            "correlation_id": "corr-1",
            "subject": "user-1",
            "agent_id": str(uuid.uuid4()),
            "session_id": str(uuid.uuid4()),
            "tool_registry_entry_id": str(uuid.uuid4()),
            "target": "/workspace/purge",
            "requested_by": "agent-runner",
        },
    )
    assert response.status_code == 401


def test_a_viewer_role_may_submit_an_approval_eligible_action(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")

    created = _create_approval_request(client, issue_token, tool_id=tool_id)

    assert created["status"] == "pending"
    assert created["tool_registry_entry_id"] == tool_id
    risk_summary = created["risk_summary"]
    assert isinstance(risk_summary, dict)
    assert risk_summary["action"] == "approval"


def test_submitting_a_non_approval_eligible_action_returns_409(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="read_only")

    response = client.post(
        "/api/v1/approvals",
        json={
            "correlation_id": "corr-allow",
            "subject": "user-1",
            "agent_id": str(uuid.uuid4()),
            "session_id": str(uuid.uuid4()),
            "tool_registry_entry_id": tool_id,
            "target": "/workspace/report.csv",
            "arguments": {"mode": "read"},
            "requested_by": "agent-runner",
        },
        headers=_headers(issue_token, roles=["viewer"]),
    )

    assert response.status_code == 409


def test_a_viewer_role_may_not_list_the_approval_queue(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.get("/api/v1/approvals", headers=_headers(issue_token, roles=["viewer"]))
    assert response.status_code == 403


def test_an_approver_role_may_list_the_approval_queue_and_see_the_change_preview(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")
    created = _create_approval_request(client, issue_token, tool_id=tool_id)

    queue_response = client.get(
        "/api/v1/approvals", headers=_headers(issue_token, roles=["approver"])
    )
    assert queue_response.status_code == 200
    queue = queue_response.json()
    assert any(row["id"] == created["id"] for row in queue["items"])
    assert queue["total"] >= 1

    preview_response = client.get(
        f"/api/v1/approvals/{created['id']}", headers=_headers(issue_token, roles=["approver"])
    )
    assert preview_response.status_code == 200
    preview = preview_response.json()
    assert preview["target"] == "https://api.example.test/transfer"
    assert preview["arguments_digest"]
    assert "reason_codes" in preview["risk_summary"]


def test_a_viewer_role_may_not_approve_a_request(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")
    created = _create_approval_request(client, issue_token, tool_id=tool_id)

    response = client.post(
        f"/api/v1/approvals/{created['id']}/approve",
        json={"approver": "not-allowed"},
        headers=_headers(issue_token, roles=["viewer"]),
    )
    assert response.status_code == 403


def test_end_to_end_an_approver_approves_a_queued_request(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")
    created = _create_approval_request(client, issue_token, tool_id=tool_id)

    response = client.post(
        f"/api/v1/approvals/{created['id']}/approve",
        json={"approver": "approver-1"},
        headers=_headers(issue_token, roles=["approver"]),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "approved"
    assert body["resolved_by"] == "test-user"  # identity from the verified token

    queue_after = client.get(
        "/api/v1/approvals", headers=_headers(issue_token, roles=["approver"])
    ).json()
    assert all(row["id"] != created["id"] for row in queue_after["items"])


def test_end_to_end_an_approver_denies_a_queued_request(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")
    created = _create_approval_request(client, issue_token, tool_id=tool_id)

    response = client.post(
        f"/api/v1/approvals/{created['id']}/deny",
        json={"approver": "approver-1"},
        headers=_headers(issue_token, roles=["approver"]),
    )

    assert response.status_code == 200
    assert response.json()["status"] == "denied"


def test_resolving_an_unknown_request_returns_404(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        f"/api/v1/approvals/{uuid.uuid4()}/approve",
        json={"approver": "approver-1"},
        headers=_headers(issue_token, roles=["approver"]),
    )
    assert response.status_code == 404


def test_an_approval_request_is_isolated_between_organizations(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """AG-T086 evidence: unlike `test_resolving_an_unknown_request_returns_404`
    above (a random id that was never registered anywhere), this creates a
    real request under one organization and proves a *different*
    organization's token - not just an unrelated id - cannot fetch, list,
    or resolve it."""
    tool_id = _create_tool(client, issue_token, side_effect_class="write")
    created = _create_approval_request(client, issue_token, tool_id=tool_id)

    other_org_token = issue_token(roles=["approver"], organization_id=str(uuid.uuid4()))
    other_org_headers = {"Authorization": f"Bearer {other_org_token}"}

    fetched = client.get(f"/api/v1/approvals/{created['id']}", headers=other_org_headers)
    assert fetched.status_code == 404

    listed = client.get("/api/v1/approvals", headers=other_org_headers)
    assert listed.status_code == 200
    # Both halves of the page envelope must respect the scope: an empty
    # `items` with a non-zero `total` would still disclose that the other
    # organization has pending approvals.
    assert listed.json()["items"] == []
    assert listed.json()["total"] == 0

    approved = client.post(
        f"/api/v1/approvals/{created['id']}/approve",
        json={"approver": "intruder"},
        headers=other_org_headers,
    )
    assert approved.status_code == 404


def test_elevated_lookup_requires_a_reason_role_and_audits_the_target(
    client: TestClient, issue_token: Callable[..., str], sqlite_session: Session
) -> None:
    from sqlalchemy import select

    from app.core.models import Organization
    from app.domain.audit.models import AuditRecord

    other = Organization(id=uuid.uuid4(), name="Fictional tenant", slug="fictional-tenant")
    sqlite_session.add(other)
    sqlite_session.commit()
    path = "/api/v1/organization-admin/lookup"
    payload = {"organization_id": str(other.id), "reason": "Resolve support ticket 42"}
    assert (
        client.post(path, json=payload, headers=_headers(issue_token, roles=["admin"])).status_code
        == 403
    )
    elevated = _headers(issue_token, roles=["organization_admin"])
    assert client.post(path, json={**payload, "reason": "   "}, headers=elevated).status_code == 422
    result = client.post(path, json=payload, headers=elevated)
    assert result.json() == {"name": other.name, "slug": other.slug}
    audit = sqlite_session.scalar(
        select(AuditRecord).where(AuditRecord.target_type == "organization_directory_lookup")
    )
    assert audit is not None and audit.reason == payload["reason"]
    assert str(audit.organization_id) == ORG_ID
