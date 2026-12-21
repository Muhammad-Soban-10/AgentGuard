"""AG-T021 evidence: SDK registration HTTP endpoint - contract tests
(request/response shape, validation) and authorization tests (both the
signed and the OIDC-authenticated path, and their failure modes)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import get_db
from app.main import app
from app.security.sdk_signing import compute_signature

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


def _signed_headers(
    body: bytes, *, organization_id: str = ORG_ID, timestamp: str | None = None
) -> dict[str, str]:
    ts = timestamp or str(int(time.time()))
    signature = compute_signature(
        settings.sdk_registration_secret, organization_id=organization_id, timestamp=ts, body=body
    )
    return {
        "Content-Type": "application/json",
        "X-AgentGuard-Organization-Id": organization_id,
        "X-AgentGuard-Timestamp": ts,
        "X-AgentGuard-Signature": signature,
    }


def _ai_system_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "entity_type": "ai_system",
        "external_id": "sdk-agent-1",
        "attributes": {
            "name": "Self-Registered Copilot",
            "purpose": "Answer tickets",
            "environment": "production",
            "owner": "sdk-client",
        },
    }
    body.update(overrides)
    return body


def test_signed_registration_creates_a_draft_untrusted_entity(client: TestClient) -> None:
    raw = json.dumps(_ai_system_body()).encode()
    response = client.post(
        "/api/v1/registry/sdk/register", content=raw, headers=_signed_headers(raw)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] is True
    assert body["entity"]["lifecycle_state"] == "draft"
    assert body["entity"]["trust_state"] == "untrusted"


def test_reregistering_the_same_external_id_updates_not_duplicates(client: TestClient) -> None:
    first_raw = json.dumps(_ai_system_body()).encode()
    first = client.post(
        "/api/v1/registry/sdk/register", content=first_raw, headers=_signed_headers(first_raw)
    ).json()
    assert first["created"] is True

    second_payload = _ai_system_body()
    second_payload["attributes"]["owner"] = "sdk-client-v2"  # type: ignore[index]
    second_raw = json.dumps(second_payload).encode()
    second = client.post(
        "/api/v1/registry/sdk/register", content=second_raw, headers=_signed_headers(second_raw)
    ).json()

    assert second["created"] is False
    assert second["entity"]["id"] == first["entity"]["id"]
    assert second["entity"]["owner"] == "sdk-client-v2"


def test_a_payload_requesting_active_trusted_is_still_forced_to_draft_untrusted(
    client: TestClient,
) -> None:
    payload = _ai_system_body()
    payload["attributes"]["lifecycle_state"] = "active"  # type: ignore[index]
    payload["attributes"]["trust_state"] = "trusted"  # type: ignore[index]
    raw = json.dumps(payload).encode()
    response = client.post(
        "/api/v1/registry/sdk/register", content=raw, headers=_signed_headers(raw)
    )
    body = response.json()
    assert body["entity"]["lifecycle_state"] == "draft"
    assert body["entity"]["trust_state"] == "untrusted"


def test_an_invalid_signature_is_401(client: TestClient) -> None:
    raw = json.dumps(_ai_system_body()).encode()
    headers = _signed_headers(raw)
    headers["X-AgentGuard-Signature"] = "0" * 64
    response = client.post("/api/v1/registry/sdk/register", content=raw, headers=headers)
    assert response.status_code == 401


def test_a_tampered_body_after_signing_is_401(client: TestClient) -> None:
    raw = json.dumps(_ai_system_body()).encode()
    headers = _signed_headers(raw)
    tampered = json.dumps(_ai_system_body(external_id="sdk-agent-tampered")).encode()
    response = client.post("/api/v1/registry/sdk/register", content=tampered, headers=headers)
    assert response.status_code == 401


def test_a_stale_timestamp_is_401(client: TestClient) -> None:
    raw = json.dumps(_ai_system_body()).encode()
    stale_timestamp = str(int(time.time()) - 3600)
    headers = _signed_headers(raw, timestamp=stale_timestamp)
    response = client.post("/api/v1/registry/sdk/register", content=raw, headers=headers)
    assert response.status_code == 401


def test_a_malformed_organization_id_header_is_401(client: TestClient) -> None:
    raw = json.dumps(_ai_system_body()).encode()
    headers = _signed_headers(raw)
    headers["X-AgentGuard-Organization-Id"] = "not-a-uuid"
    response = client.post("/api/v1/registry/sdk/register", content=raw, headers=headers)
    assert response.status_code == 401


def test_no_authentication_at_all_is_401(client: TestClient) -> None:
    raw = json.dumps(_ai_system_body()).encode()
    response = client.post(
        "/api/v1/registry/sdk/register", content=raw, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 401


def test_an_oidc_admin_bearer_token_can_register(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    token = issue_token(roles=["admin"], organization_id=ORG_ID)
    raw = json.dumps(_ai_system_body()).encode()
    response = client.post(
        "/api/v1/registry/sdk/register",
        content=raw,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert response.json()["created"] is True


@pytest.mark.parametrize("role", ["viewer", "analyst", "approver"])
def test_an_oidc_token_without_connector_admin_is_403(
    client: TestClient, issue_token: Callable[..., str], role: str
) -> None:
    token = issue_token(roles=[role], organization_id=ORG_ID)
    raw = json.dumps(_ai_system_body()).encode()
    response = client.post(
        "/api/v1/registry/sdk/register",
        content=raw,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403


def test_an_invalid_oidc_token_is_401(client: TestClient) -> None:
    raw = json.dumps(_ai_system_body()).encode()
    response = client.post(
        "/api/v1/registry/sdk/register",
        content=raw,
        headers={"Content-Type": "application/json", "Authorization": "Bearer not-a-real-token"},
    )
    assert response.status_code == 401


def test_bearer_token_takes_priority_over_signature_headers_when_both_present(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """If both credential kinds are present, the stronger one (bearer
    token) decides the outcome - here, an invalid signature alongside a
    valid admin token must still succeed."""
    token = issue_token(roles=["admin"], organization_id=ORG_ID)
    raw = json.dumps(_ai_system_body()).encode()
    headers = _signed_headers(raw)
    headers["X-AgentGuard-Signature"] = "0" * 64  # invalid, should be ignored
    headers["Authorization"] = f"Bearer {token}"
    response = client.post("/api/v1/registry/sdk/register", content=raw, headers=headers)
    assert response.status_code == 200


def test_registration_is_scoped_to_the_signed_organization(client: TestClient) -> None:
    raw = json.dumps(_ai_system_body()).encode()
    client.post("/api/v1/registry/sdk/register", content=raw, headers=_signed_headers(raw))

    other_org_raw = json.dumps(_ai_system_body(external_id="sdk-agent-other-org")).encode()
    other_response = client.post(
        "/api/v1/registry/sdk/register",
        content=other_org_raw,
        headers=_signed_headers(other_org_raw, organization_id=OTHER_ORG_ID),
    )
    assert other_response.status_code == 200
    assert other_response.json()["entity"]["organization_id"] == OTHER_ORG_ID


def test_an_unknown_entity_type_is_422(client: TestClient) -> None:
    payload = _ai_system_body(entity_type="mcp_server_registry_entry")
    raw = json.dumps(payload).encode()
    response = client.post(
        "/api/v1/registry/sdk/register", content=raw, headers=_signed_headers(raw)
    )
    assert response.status_code == 422


def test_a_payload_missing_required_attributes_is_422(client: TestClient) -> None:
    payload = _ai_system_body(attributes={"name": "Incomplete"})
    raw = json.dumps(payload).encode()
    response = client.post(
        "/api/v1/registry/sdk/register", content=raw, headers=_signed_headers(raw)
    )
    assert response.status_code == 422


def test_an_invalid_correlation_id_is_422(client: TestClient) -> None:
    payload = _ai_system_body(correlation_id="not valid! has spaces and punctuation :(")
    raw = json.dumps(payload).encode()
    response = client.post(
        "/api/v1/registry/sdk/register", content=raw, headers=_signed_headers(raw)
    )
    assert response.status_code == 422


def test_malformed_json_body_is_422(client: TestClient) -> None:
    raw = b"not json"
    response = client.post(
        "/api/v1/registry/sdk/register", content=raw, headers=_signed_headers(raw)
    )
    assert response.status_code == 422


def test_registering_an_agent_end_to_end(client: TestClient) -> None:
    payload = {
        "entity_type": "agent_registry_entry",
        "external_id": "sdk-agent-99",
        "attributes": {
            "name": "Triage Agent",
            "framework": "langchain",
            "owner": "sdk-client",
            "purpose": "Triage inbound tickets",
            "environment": "production",
        },
    }
    raw = json.dumps(payload).encode()
    response = client.post(
        "/api/v1/registry/sdk/register", content=raw, headers=_signed_headers(raw)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["entity_type"] == "agent_registry_entry"
    assert body["entity"]["lifecycle_state"] == "draft"
