"""AG-T060 evidence (API layer): the tool-authorization endpoints through
real HTTP requests - auth/RBAC included, not just the underlying service
calls (mirrors `test_prompt_rag_inspection_api.py`'s AG-T045 pattern).
`get_db` is overridden to the `sqlite_session` fixture's engine, same as
`test_registry_api.py` - these endpoints (unlike prompt/RAG inspection) are
DB-backed, so they need it to run without a live Postgres.

Covers: unauthenticated rejection, read-vs-write RBAC enforcement, an
end-to-end blocked example, an end-to-end allowed example, and a trust-diff
(`change-alert`) example - the "blocked/approved examples" and "trust
diffs" evidence named for AG-T060.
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
    client: TestClient,
    issue_token: Callable[..., str],
    *,
    side_effect_class: str,
    mcp_server_id: str | None = None,
) -> str:
    response = client.post(
        "/api/v1/registry/tools",
        json={
            "mcp_server_id": mcp_server_id,
            "name": f"tool-{uuid.uuid4()}",
            "tool_schema": {"type": "object", "properties": {}},
            "capability_tags": [],
            "side_effect_class": side_effect_class,
        },
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _create_mcp_server(client: TestClient, issue_token: Callable[..., str]) -> str:
    response = client.post(
        "/api/v1/registry/mcp-servers",
        json={
            "name": f"server-{uuid.uuid4()}",
            "endpoint_reference": "https://mcp.example.test",
            "transport": "http",
            "owner": "team-platform",
            "trust_state": "trusted",
        },
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def test_evaluate_requires_authentication(client: TestClient) -> None:
    response = client.post(
        "/api/v1/tool-authorization/evaluate",
        json={
            "correlation_id": "corr-1",
            "subject": "user-1",
            "agent_id": str(uuid.uuid4()),
            "session_id": str(uuid.uuid4()),
            "tool_registry_entry_id": str(uuid.uuid4()),
            "target": "/workspace/report.csv",
        },
    )
    assert response.status_code == 401


def test_a_viewer_role_may_call_evaluate(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="read_only")

    response = client.post(
        "/api/v1/tool-authorization/evaluate",
        json={
            "correlation_id": "corr-2",
            "subject": "user-1",
            "agent_id": str(uuid.uuid4()),
            "session_id": str(uuid.uuid4()),
            "tool_registry_entry_id": tool_id,
            "target": "/workspace/report.csv",
            "arguments": {"mode": "read"},
        },
        headers=_headers(issue_token, roles=["viewer"]),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["decision"]["action"] == "allow"


def test_a_viewer_role_may_not_create_a_risk_profile(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")

    response = client.post(
        "/api/v1/tool-authorization/risk-profiles",
        json={
            "tool_registry_entry_id": tool_id,
            "target_class": "filesystem",
            "data_classes_accessed": [],
            "reversible": True,
            "default_obligations": [],
        },
        headers=_headers(issue_token, roles=["viewer"]),
    )

    assert response.status_code == 403


def test_a_viewer_role_may_not_call_change_alert(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")

    response = client.post(
        "/api/v1/tool-authorization/change-alert",
        json={
            "tool_registry_entry_id": tool_id,
            "schema": {"type": "object"},
            "changed_by": "user-1",
        },
        headers=_headers(issue_token, roles=["viewer"]),
    )

    assert response.status_code == 403


def test_end_to_end_blocked_example_an_unprofiled_external_write_is_blocked(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """Documented "blocked example" evidence: an unprofiled tool whose side
    effect is external and irreversible - the baseline table's
    (EXTERNAL_EFFECT, reversible=False) entry - is blocked outright."""
    tool_id = _create_tool(client, issue_token, side_effect_class="external_effect")

    response = client.post(
        "/api/v1/tool-authorization/evaluate",
        json={
            "correlation_id": "corr-block-1",
            "subject": "user-1",
            "agent_id": str(uuid.uuid4()),
            "session_id": str(uuid.uuid4()),
            "tool_registry_entry_id": tool_id,
            "target": "https://payments.example.test/transfer",
            "arguments": {"amount": 100},
        },
        headers=_headers(issue_token, roles=["viewer"]),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["decision"]["action"] == "block"
    assert body["human_reasons"]


def test_end_to_end_allowed_example_a_profiled_reversible_write_is_allowed(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """Documented "approved example" evidence: a tool profiled as reversible
    with a write side effect resolves to allow, per the baseline table's
    (WRITE, reversible=True) entry."""
    tool_id = _create_tool(client, issue_token, side_effect_class="write")

    profile_response = client.post(
        "/api/v1/tool-authorization/risk-profiles",
        json={
            "tool_registry_entry_id": tool_id,
            "target_class": "filesystem",
            "data_classes_accessed": ["internal"],
            "reversible": True,
            "default_obligations": [],
        },
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert profile_response.status_code == 201, profile_response.text

    response = client.post(
        "/api/v1/tool-authorization/evaluate",
        json={
            "correlation_id": "corr-allow-1",
            "subject": "user-1",
            "agent_id": str(uuid.uuid4()),
            "session_id": str(uuid.uuid4()),
            "tool_registry_entry_id": tool_id,
            "target": "/workspace/notes.txt",
            "arguments": {"content": "hello"},
        },
        headers=_headers(issue_token, roles=["viewer"]),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["decision"]["action"] == "allow"


def test_evaluate_returns_404_for_an_unregistered_tool(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        "/api/v1/tool-authorization/evaluate",
        json={
            "correlation_id": "corr-404",
            "subject": "user-1",
            "agent_id": str(uuid.uuid4()),
            "session_id": str(uuid.uuid4()),
            "tool_registry_entry_id": str(uuid.uuid4()),
            "target": "/workspace/report.csv",
        },
        headers=_headers(issue_token, roles=["viewer"]),
    )
    assert response.status_code == 404


def test_evaluate_is_scoped_to_the_calling_organizations_own_tool_registry(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """AG-T086 evidence: unlike `test_evaluate_returns_404_for_an_unregistered_tool`
    above (a random id that was never registered anywhere), this proves a
    *different* organization's token cannot get a policy decision against a
    tool that genuinely exists - just not in its own organization."""
    tool_id = _create_tool(client, issue_token, side_effect_class="write")

    other_org_token = issue_token(roles=["viewer"], organization_id=str(uuid.uuid4()))
    response = client.post(
        "/api/v1/tool-authorization/evaluate",
        json={
            "correlation_id": "corr-cross-org",
            "subject": "user-1",
            "agent_id": str(uuid.uuid4()),
            "session_id": str(uuid.uuid4()),
            "tool_registry_entry_id": tool_id,
            "target": "/workspace/report.csv",
        },
        headers={"Authorization": f"Bearer {other_org_token}"},
    )
    assert response.status_code == 404


def test_trust_diff_example_a_changed_tool_downgrades_its_mcp_servers_trust(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """Documented "trust diffs" evidence: a fresh schema observation that
    differs from the tool's prior fingerprint downgrades its owning MCP
    server's trust state (AG-T052-T053)."""
    server_id = _create_mcp_server(client, issue_token)
    tool_id = _create_tool(client, issue_token, side_effect_class="write", mcp_server_id=server_id)

    first = client.post(
        "/api/v1/tool-authorization/change-alert",
        json={
            "tool_registry_entry_id": tool_id,
            "mcp_server_id": server_id,
            "schema": {"type": "object", "properties": {"a": {"type": "string"}}},
            "changed_by": "user-1",
        },
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert first.status_code == 200, first.text
    assert first.json()["changed"] is False  # first-ever observation: nothing to diff against
    assert first.json()["trust_downgraded"] is False

    second = client.post(
        "/api/v1/tool-authorization/change-alert",
        json={
            "tool_registry_entry_id": tool_id,
            "mcp_server_id": server_id,
            "schema": {
                "type": "object",
                "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
            },
            "changed_by": "user-1",
        },
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert second.status_code == 200, second.text
    body = second.json()
    assert body["changed"] is True
    assert body["trust_downgraded"] is True
    assert body["previous_trust_state"] == "trusted"
    assert body["new_trust_state"] == "restricted"


def test_change_alert_returns_404_for_an_unregistered_mcp_server(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    tool_id = _create_tool(client, issue_token, side_effect_class="write")

    response = client.post(
        "/api/v1/tool-authorization/change-alert",
        json={
            "tool_registry_entry_id": tool_id,
            "mcp_server_id": str(uuid.uuid4()),
            "schema": {"type": "object"},
            "changed_by": "user-1",
        },
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert response.status_code == 404
