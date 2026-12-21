"""AG-T019 evidence: relationship graph HTTP endpoints - real requests
through FastAPI's dependency injection, same pattern as test_registry_api.py."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.main import app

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


def _admin_headers(
    issue_token: Callable[..., str], organization_id: str = ORG_ID
) -> dict[str, str]:
    token = issue_token(roles=["admin"], organization_id=organization_id)
    return {"Authorization": f"Bearer {token}"}


def _create_ai_system(client: TestClient, issue_token: Callable[..., str], name: str) -> str:
    response = client.post(
        "/api/v1/registry/ai-systems",
        json={"name": name, "purpose": "p", "environment": "production", "owner": "a@example.test"},
        headers=_admin_headers(issue_token),
    )
    result: str = response.json()["id"]
    return result


def _create_agent(client: TestClient, issue_token: Callable[..., str], name: str) -> str:
    response = client.post(
        "/api/v1/registry/agents",
        json={
            "name": name,
            "framework": "langchain",
            "owner": "a@example.test",
            "purpose": "p",
            "environment": "production",
        },
        headers=_admin_headers(issue_token),
    )
    result: str = response.json()["id"]
    return result


def test_create_relationship_then_query_from_both_ends(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    system_id = _create_ai_system(client, issue_token, "Support Copilot")
    agent_id = _create_agent(client, issue_token, "Triage Agent")

    created = client.post(
        "/api/v1/registry/relationships",
        json={
            "source_entity_type": "ai_system",
            "source_entity_id": system_id,
            "target_entity_type": "agent_registry_entry",
            "target_entity_id": agent_id,
            "relationship_kind": "owns_agent",
        },
        headers=_admin_headers(issue_token),
    )
    assert created.status_code == 201

    from_system = client.get(
        f"/api/v1/registry/relationships/ai_system/{system_id}", headers=_admin_headers(issue_token)
    )
    from_agent = client.get(
        f"/api/v1/registry/relationships/agent_registry_entry/{agent_id}",
        headers=_admin_headers(issue_token),
    )
    assert from_system.status_code == 200
    assert from_agent.status_code == 200
    assert len(from_system.json()) == 1
    assert len(from_agent.json()) == 1
    assert from_system.json()[0]["id"] == from_agent.json()[0]["id"]


def test_relationship_to_an_unknown_entity_is_rejected(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    system_id = _create_ai_system(client, issue_token, "Support Copilot")

    response = client.post(
        "/api/v1/registry/relationships",
        json={
            "source_entity_type": "ai_system",
            "source_entity_id": system_id,
            "target_entity_type": "agent_registry_entry",
            "target_entity_id": str(uuid.uuid4()),
            "relationship_kind": "owns_agent",
        },
        headers=_admin_headers(issue_token),
    )
    assert response.status_code == 404


def test_relationship_across_organizations_is_rejected(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    system_id = _create_ai_system(client, issue_token, "Org A System")
    other_org_agent = client.post(
        "/api/v1/registry/agents",
        json={
            "name": "Org B Agent",
            "framework": "langchain",
            "owner": "b@example.test",
            "purpose": "p",
            "environment": "production",
        },
        headers=_admin_headers(issue_token, OTHER_ORG_ID),
    ).json()

    response = client.post(
        "/api/v1/registry/relationships",
        json={
            "source_entity_type": "ai_system",
            "source_entity_id": system_id,
            "target_entity_type": "agent_registry_entry",
            "target_entity_id": other_org_agent["id"],
            "relationship_kind": "owns_agent",
        },
        headers=_admin_headers(issue_token, ORG_ID),
    )
    assert response.status_code == 404


def test_create_relationship_rejects_an_invalid_entity_type(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    system_id = _create_ai_system(client, issue_token, "Support Copilot")
    response = client.post(
        "/api/v1/registry/relationships",
        json={
            "source_entity_type": "not_a_real_entity_type",
            "source_entity_id": system_id,
            "target_entity_type": "ai_system",
            "target_entity_id": system_id,
            "relationship_kind": "depends_on",
        },
        headers=_admin_headers(issue_token),
    )
    assert response.status_code == 422


def test_unauthenticated_request_is_401(client: TestClient) -> None:
    response = client.get(f"/api/v1/registry/relationships/ai_system/{uuid.uuid4()}")
    assert response.status_code == 401
