"""AG-T071-T072 evidence (API layer): sandbox preview and cancel endpoints
through real HTTP requests. Same `get_db` override pattern as
`test_approval_api.py`."""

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
            "target": "https://api.example.test/transfer",
            "arguments": {},
            "requested_by": "agent-runner",
        },
        headers=_headers(issue_token, roles=["viewer"]),
    )
    assert response.status_code == 201, response.text
    result: dict[str, object] = response.json()
    return result


def test_a_viewer_role_may_not_cancel_a_request(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")
    created = _create_approval_request(client, issue_token, tool_id=tool_id)

    response = client.post(
        f"/api/v1/approvals/{created['id']}/cancel",
        json={"cancelled_by": "not-allowed"},
        headers=_headers(issue_token, roles=["viewer"]),
    )
    assert response.status_code == 403


def test_an_approver_can_cancel_a_pending_request(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")
    created = _create_approval_request(client, issue_token, tool_id=tool_id)

    response = client.post(
        f"/api/v1/approvals/{created['id']}/cancel",
        json={"cancelled_by": "approver-1"},
        headers=_headers(issue_token, roles=["approver"]),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "cancelled"
    assert body["resolved_by"] == "approver-1"


def test_cancelling_an_unknown_request_returns_404(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        f"/api/v1/approvals/{uuid.uuid4()}/cancel",
        json={"cancelled_by": "approver-1"},
        headers=_headers(issue_token, roles=["approver"]),
    )
    assert response.status_code == 404


def test_a_viewer_role_may_not_run_a_sandbox_preview(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")
    created = _create_approval_request(client, issue_token, tool_id=tool_id)

    response = client.post(
        f"/api/v1/approvals/{created['id']}/sandbox",
        json={"mode": "safe_preview", "executed_by": "not-allowed"},
        headers=_headers(issue_token, roles=["viewer"]),
    )
    assert response.status_code == 403


def test_an_approver_can_run_a_safe_preview_sandbox_and_list_it(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")
    created = _create_approval_request(client, issue_token, tool_id=tool_id)

    response = client.post(
        f"/api/v1/approvals/{created['id']}/sandbox",
        json={"mode": "safe_preview", "executed_by": "approver-1"},
        headers=_headers(issue_token, roles=["approver"]),
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["mode"] == "safe_preview"
    assert body["output_preview"]["target"] == created["target"]

    list_response = client.get(
        f"/api/v1/approvals/{created['id']}/sandbox",
        headers=_headers(issue_token, roles=["approver"]),
    )
    assert list_response.status_code == 200
    assert len(list_response.json()) == 1


def test_a_fixture_sandbox_preview_never_leaks_a_secret_value(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")
    created = _create_approval_request(client, issue_token, tool_id=tool_id)

    response = client.post(
        f"/api/v1/approvals/{created['id']}/sandbox",
        json={
            "mode": "fixture",
            "executed_by": "approver-1",
            "fixture_output": {
                "message": "key: sk-TEST1234567890ABCDEF1234567890",
            },
        },
        headers=_headers(issue_token, roles=["approver"]),
    )

    assert response.status_code == 201, response.text
    assert "sk-TEST1234567890ABCDEF1234567890" not in str(response.json())


def test_fixture_mode_without_fixture_output_returns_400(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")
    created = _create_approval_request(client, issue_token, tool_id=tool_id)

    response = client.post(
        f"/api/v1/approvals/{created['id']}/sandbox",
        json={"mode": "fixture", "executed_by": "approver-1"},
        headers=_headers(issue_token, roles=["approver"]),
    )
    assert response.status_code == 400


def test_sandbox_preview_against_a_resolved_request_returns_409(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")
    created = _create_approval_request(client, issue_token, tool_id=tool_id)
    client.post(
        f"/api/v1/approvals/{created['id']}/approve",
        json={"approver": "approver-1"},
        headers=_headers(issue_token, roles=["approver"]),
    )

    response = client.post(
        f"/api/v1/approvals/{created['id']}/sandbox",
        json={"mode": "safe_preview", "executed_by": "approver-1"},
        headers=_headers(issue_token, roles=["approver"]),
    )
    assert response.status_code == 409
