"""AG-T012-T015 evidence: full HTTP-level CRUD/API tests for the registry
endpoints - real requests through FastAPI's dependency injection (auth,
RBAC, organization scoping), not just the underlying service functions.
`get_db` is overridden to the `sqlite_session` fixture's engine so these
run without a live Postgres, the same trade-off AG-T005's tests make.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.domain.registry.schema_hash import hash_tool_schema
from app.main import app

ORG_ID = "11111111-1111-4111-8111-111111111111"
OTHER_ORG_ID = "22222222-2222-4222-8222-222222222222"


@pytest.fixture
def client(sqlite_session: Session) -> Generator[TestClient, None, None]:
    def _get_db_override() -> Generator[Session, None, None]:
        # Mirrors app.core.db.get_db's rollback-on-exception behaviour (see
        # its docstring) - this fixture reuses one session across every
        # request in a test rather than opening a fresh one per request, so
        # without this an IntegrityError-triggering request would leave the
        # session unusable for the rest of the test.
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
    token = issue_token(roles=roles, organization_id=organization_id)
    return {"Authorization": f"Bearer {token}"}


def _admin_headers(
    issue_token: Callable[..., str], organization_id: str = ORG_ID
) -> dict[str, str]:
    return _headers(issue_token, roles=["admin"], organization_id=organization_id)


class TestAISystemsCrud:
    def test_create_then_get_round_trips(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        payload = {
            "name": "Support Copilot",
            "purpose": "Answer customer tickets",
            "environment": "production",
            "owner": "team-a@example.test",
        }
        create_response = client.post(
            "/api/v1/registry/ai-systems", json=payload, headers=_admin_headers(issue_token)
        )
        assert create_response.status_code == 201
        created = create_response.json()
        assert created["name"] == "Support Copilot"
        assert created["lifecycle_state"] == "draft"
        assert created["trust_state"] == "untrusted"

        get_response = client.get(
            f"/api/v1/registry/ai-systems/{created['id']}", headers=_admin_headers(issue_token)
        )
        assert get_response.status_code == 200
        assert get_response.json()["id"] == created["id"]

    def test_list_only_returns_the_callers_organization(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        client.post(
            "/api/v1/registry/ai-systems",
            json={
                "name": "Org A System",
                "purpose": "p",
                "environment": "development",
                "owner": "a@example.test",
            },
            headers=_admin_headers(issue_token, ORG_ID),
        )
        client.post(
            "/api/v1/registry/ai-systems",
            json={
                "name": "Org B System",
                "purpose": "p",
                "environment": "development",
                "owner": "b@example.test",
            },
            headers=_admin_headers(issue_token, OTHER_ORG_ID),
        )

        page_a = client.get(
            "/api/v1/registry/ai-systems", headers=_admin_headers(issue_token, ORG_ID)
        ).json()
        page_b = client.get(
            "/api/v1/registry/ai-systems", headers=_admin_headers(issue_token, OTHER_ORG_ID)
        ).json()

        assert {s["name"] for s in page_a["items"]} == {"Org A System"}
        assert {s["name"] for s in page_b["items"]} == {"Org B System"}
        # The envelope's `total` is counted under the same organization
        # scope as its `items` - a leaking count would disclose the other
        # organization's row volume even with its rows correctly filtered out.
        assert page_a["total"] == 1
        assert page_b["total"] == 1
        assert page_a["next_offset"] is None

    def test_get_unknown_id_is_404(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        response = client.get(
            f"/api/v1/registry/ai-systems/{uuid.uuid4()}", headers=_admin_headers(issue_token)
        )
        assert response.status_code == 404

    def test_get_across_organizations_is_404_not_403(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        create_response = client.post(
            "/api/v1/registry/ai-systems",
            json={
                "name": "Org A System",
                "purpose": "p",
                "environment": "development",
                "owner": "a@example.test",
            },
            headers=_admin_headers(issue_token, ORG_ID),
        )
        entity_id = create_response.json()["id"]

        response = client.get(
            f"/api/v1/registry/ai-systems/{entity_id}",
            headers=_admin_headers(issue_token, OTHER_ORG_ID),
        )
        assert response.status_code == 404

    def test_patch_updates_lifecycle_and_trust_state(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        created = client.post(
            "/api/v1/registry/ai-systems",
            json={
                "name": "Support Copilot",
                "purpose": "p",
                "environment": "production",
                "owner": "a@example.test",
            },
            headers=_admin_headers(issue_token),
        ).json()

        response = client.patch(
            f"/api/v1/registry/ai-systems/{created['id']}",
            json={"trust_state": "trusted", "lifecycle_state": "active"},
            headers=_admin_headers(issue_token),
        )
        assert response.status_code == 200
        body = response.json()
        assert body["trust_state"] == "trusted"
        assert body["lifecycle_state"] == "active"
        assert body["version"] == 2

    @pytest.mark.parametrize("role", ["viewer", "analyst", "approver"])
    def test_write_endpoints_are_forbidden_for_non_admin_roles(
        self, client: TestClient, issue_token: Callable[..., str], role: str
    ) -> None:
        response = client.post(
            "/api/v1/registry/ai-systems",
            json={
                "name": "Support Copilot",
                "purpose": "p",
                "environment": "production",
                "owner": "a@example.test",
            },
            headers=_headers(issue_token, roles=[role]),
        )
        assert response.status_code == 403

    @pytest.mark.parametrize("role", ["viewer", "analyst", "approver", "admin"])
    def test_read_endpoints_are_allowed_for_every_role(
        self, client: TestClient, issue_token: Callable[..., str], role: str
    ) -> None:
        response = client.get(
            "/api/v1/registry/ai-systems", headers=_headers(issue_token, roles=[role])
        )
        assert response.status_code == 200

    def test_unauthenticated_request_is_401_not_403(self, client: TestClient) -> None:
        response = client.get("/api/v1/registry/ai-systems")
        assert response.status_code == 401

    def test_create_rejects_an_invalid_environment(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        response = client.post(
            "/api/v1/registry/ai-systems",
            json={
                "name": "Bad System",
                "purpose": "p",
                "environment": "not-a-real-environment",
                "owner": "a@example.test",
            },
            headers=_admin_headers(issue_token),
        )
        assert response.status_code == 422

    def test_duplicate_name_within_an_organization_is_rejected(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        payload = {
            "name": "Support Copilot",
            "purpose": "p",
            "environment": "production",
            "owner": "a@example.test",
        }
        first = client.post(
            "/api/v1/registry/ai-systems", json=payload, headers=_admin_headers(issue_token)
        )
        assert first.status_code == 201

        second = client.post(
            "/api/v1/registry/ai-systems", json=payload, headers=_admin_headers(issue_token)
        )
        assert second.status_code >= 400


class TestModelRegistryCrud:
    def test_create_then_list(self, client: TestClient, issue_token: Callable[..., str]) -> None:
        response = client.post(
            "/api/v1/registry/models",
            json={"provider": "openai", "model_name": "gpt-4o", "version_label": "2024-08-06"},
            headers=_admin_headers(issue_token),
        )
        assert response.status_code == 201
        body = response.json()
        assert body["provider"] == "openai"
        assert body["version_label"] == "2024-08-06"

        listed = client.get("/api/v1/registry/models", headers=_admin_headers(issue_token)).json()
        assert len(listed["items"]) == 1
        assert listed["total"] == 1

    def test_rejects_a_malformed_version_label(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        response = client.post(
            "/api/v1/registry/models",
            json={"provider": "openai", "model_name": "gpt-4o", "version_label": "has space"},
            headers=_admin_headers(issue_token),
        )
        assert response.status_code == 422


class TestAgentRegistryCrud:
    def test_create_get_update_and_history(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        created = client.post(
            "/api/v1/registry/agents",
            json={
                "name": "Triage Agent",
                "framework": "langchain",
                "owner": "team-a@example.test",
                "purpose": "Triage inbound tickets",
                "environment": "production",
            },
            headers=_admin_headers(issue_token),
        ).json()
        assert created["lifecycle_state"] == "draft"

        update = client.patch(
            f"/api/v1/registry/agents/{created['id']}",
            json={"lifecycle_state": "approved"},
            headers=_admin_headers(issue_token),
        )
        assert update.status_code == 200
        assert update.json()["lifecycle_state"] == "approved"

        history = client.get(
            f"/api/v1/registry/agents/{created['id']}/history", headers=_admin_headers(issue_token)
        )
        assert history.status_code == 200
        events = history.json()
        assert len(events) == 1
        assert events[0]["field"] == "lifecycle_state"
        assert events[0]["old_value"] == "draft"
        assert events[0]["new_value"] == "approved"

    def test_history_of_an_unknown_agent_is_404(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        response = client.get(
            f"/api/v1/registry/agents/{uuid.uuid4()}/history", headers=_admin_headers(issue_token)
        )
        assert response.status_code == 404


class TestMemoryStoreRegistryCrud:
    def test_create_then_get(self, client: TestClient, issue_token: Callable[..., str]) -> None:
        created = client.post(
            "/api/v1/registry/memory-stores",
            json={
                "name": "Conversation Memory",
                "memory_type": "episodic",
                "retention_days": 30,
                "compartment": "tenant-a",
                "owner": "team-a@example.test",
            },
            headers=_admin_headers(issue_token),
        )
        assert created.status_code == 201
        body = created.json()
        assert body["memory_type"] == "episodic"
        assert body["trust_state"] == "untrusted"

        fetched = client.get(
            f"/api/v1/registry/memory-stores/{body['id']}", headers=_admin_headers(issue_token)
        )
        assert fetched.status_code == 200

    def test_rejects_a_non_positive_retention(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        response = client.post(
            "/api/v1/registry/memory-stores",
            json={
                "name": "Bad Memory",
                "memory_type": "episodic",
                "retention_days": 0,
                "compartment": "tenant-a",
                "owner": "team-a@example.test",
            },
            headers=_admin_headers(issue_token),
        )
        assert response.status_code == 422


class TestMcpServerRegistryCrud:
    def test_register_then_revoke(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        created = client.post(
            "/api/v1/registry/mcp-servers",
            json={
                "name": "Internal Tools Server",
                "endpoint_reference": "https://mcp.internal.example.test",
                "transport": "http",
                "owner": "team-a@example.test",
                "trust_state": "trusted",
            },
            headers=_admin_headers(issue_token),
        )
        assert created.status_code == 201
        body = created.json()
        assert body["trust_state"] == "trusted"

        revoked = client.patch(
            f"/api/v1/registry/mcp-servers/{body['id']}",
            json={"trust_state": "revoked"},
            headers=_admin_headers(issue_token),
        )
        assert revoked.status_code == 200
        assert revoked.json()["trust_state"] == "revoked"

        history = client.get(
            f"/api/v1/registry/mcp-servers/{body['id']}/history",
            headers=_admin_headers(issue_token),
        )
        assert history.status_code == 200
        events = history.json()
        assert len(events) == 1
        assert events[0]["field"] == "trust_state"
        assert events[0]["new_value"] == "revoked"

    def test_history_of_an_unknown_server_is_404(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        response = client.get(
            f"/api/v1/registry/mcp-servers/{uuid.uuid4()}/history",
            headers=_admin_headers(issue_token),
        )
        assert response.status_code == 404


class TestToolRegistryCrud:
    def test_create_computes_a_schema_digest_and_does_not_persist_the_schema(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        tool_schema: dict[str, object] = {
            "type": "object",
            "properties": {"to": {"type": "string"}, "body": {"type": "string"}},
            "required": ["to", "body"],
        }
        response = client.post(
            "/api/v1/registry/tools",
            json={
                "name": "send_email",
                "tool_schema": tool_schema,
                "capability_tags": ["email", "external"],
                "side_effect_class": "external_effect",
                "risk_default": "high",
            },
            headers=_admin_headers(issue_token),
        )
        assert response.status_code == 201
        body = response.json()
        assert "tool_schema" not in body
        assert "schema" not in body
        assert len(body["schema_digest"]) == 64
        assert body["schema_digest"] == hash_tool_schema(tool_schema)

    def test_two_schemas_differing_only_in_key_order_hash_identically(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        first = client.post(
            "/api/v1/registry/tools",
            json={
                "name": "tool_a",
                "tool_schema": {"a": 1, "b": 2},
                "side_effect_class": "read_only",
            },
            headers=_admin_headers(issue_token),
        ).json()
        second = client.post(
            "/api/v1/registry/tools",
            json={
                "name": "tool_b",
                "tool_schema": {"b": 2, "a": 1},
                "side_effect_class": "read_only",
            },
            headers=_admin_headers(issue_token),
        ).json()
        assert first["schema_digest"] == second["schema_digest"]

    def test_a_changed_schema_produces_a_different_digest(
        self, client: TestClient, issue_token: Callable[..., str]
    ) -> None:
        first = client.post(
            "/api/v1/registry/tools",
            json={
                "name": "tool_a",
                "tool_schema": {"type": "object"},
                "side_effect_class": "read_only",
            },
            headers=_admin_headers(issue_token),
        ).json()
        second = client.post(
            "/api/v1/registry/tools",
            json={
                "name": "tool_c",
                "tool_schema": {"type": "string"},
                "side_effect_class": "read_only",
            },
            headers=_admin_headers(issue_token),
        ).json()
        assert first["schema_digest"] != second["schema_digest"]


class TestDataSourceRegistryCrud:
    def test_create_then_get(self, client: TestClient, issue_token: Callable[..., str]) -> None:
        created = client.post(
            "/api/v1/registry/data-sources",
            json={
                "name": "Knowledge Base",
                "data_class": "internal",
                "acl_mode": "inherit",
                "owner": "team-a@example.test",
            },
            headers=_admin_headers(issue_token),
        )
        assert created.status_code == 201
        body = created.json()
        assert body["data_class"] == "internal"
        assert body["trust_state"] == "untrusted"

        fetched = client.get(
            f"/api/v1/registry/data-sources/{body['id']}", headers=_admin_headers(issue_token)
        )
        assert fetched.status_code == 200
