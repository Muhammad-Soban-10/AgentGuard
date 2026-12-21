"""AG-T024 evidence: valid/invalid client tests for gateway client
authentication."""

from __future__ import annotations

import uuid

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import GatewayClientCredential, Settings
from app.security.client_auth import (
    CLIENT_ID_HEADER,
    CLIENT_SECRET_HEADER,
    GatewayClientAuthError,
    GatewayClientAuthorizationError,
    GatewayClientIdentity,
    require_client_authorized_for_organization,
    resolve_gateway_client,
)

ORG_A = uuid.UUID("11111111-1111-4111-8111-111111111111")
ORG_B = uuid.UUID("22222222-2222-4222-8222-222222222222")


def _settings_with_one_client() -> Settings:
    return Settings.model_validate(
        {
            "gateway_clients": {
                "client-a": {"secret": "real-secret-a", "organization_id": str(ORG_A)}
            }
        }
    )


def _build_app(settings: Settings) -> FastAPI:
    app = FastAPI()

    @app.get("/whoami")
    async def whoami(request: Request) -> dict[str, str]:
        identity = resolve_gateway_client(request, settings=settings)
        return {"client_id": identity.client_id, "organization_id": str(identity.organization_id)}

    return app


# --- resolve_gateway_client: valid client ---


def test_valid_client_id_and_secret_resolves_the_bound_organization() -> None:
    settings = _settings_with_one_client()
    client = TestClient(_build_app(settings))

    response = client.get(
        "/whoami",
        headers={CLIENT_ID_HEADER: "client-a", CLIENT_SECRET_HEADER: "real-secret-a"},
    )

    assert response.status_code == 200
    assert response.json() == {"client_id": "client-a", "organization_id": str(ORG_A)}


# --- resolve_gateway_client: invalid clients ---


def test_missing_headers_are_rejected() -> None:
    settings = _settings_with_one_client()
    client = TestClient(_build_app(settings))

    response = client.get("/whoami")

    assert response.status_code == 401


def test_missing_secret_header_is_rejected() -> None:
    settings = _settings_with_one_client()
    client = TestClient(_build_app(settings))

    response = client.get("/whoami", headers={CLIENT_ID_HEADER: "client-a"})

    assert response.status_code == 401


def test_unknown_client_id_is_rejected() -> None:
    settings = _settings_with_one_client()
    client = TestClient(_build_app(settings))

    response = client.get(
        "/whoami",
        headers={CLIENT_ID_HEADER: "no-such-client", CLIENT_SECRET_HEADER: "anything"},
    )

    assert response.status_code == 401


def test_wrong_secret_for_a_known_client_id_is_rejected() -> None:
    settings = _settings_with_one_client()
    client = TestClient(_build_app(settings))

    response = client.get(
        "/whoami",
        headers={CLIENT_ID_HEADER: "client-a", CLIENT_SECRET_HEADER: "wrong-secret"},
    )

    assert response.status_code == 401


def test_unknown_and_wrong_secret_failures_carry_the_same_status_and_message_shape() -> None:
    # Deliberately not distinguishing "unknown client" from "wrong secret"
    # in the response protects against client-id enumeration.
    settings = _settings_with_one_client()
    client = TestClient(_build_app(settings))

    unknown = client.get(
        "/whoami",
        headers={CLIENT_ID_HEADER: "no-such-client", CLIENT_SECRET_HEADER: "x"},
    )
    wrong_secret = client.get(
        "/whoami",
        headers={CLIENT_ID_HEADER: "client-a", CLIENT_SECRET_HEADER: "wrong"},
    )

    assert unknown.status_code == wrong_secret.status_code == 401
    assert set(unknown.json()) == set(wrong_secret.json()) == {"detail"}


# --- require_client_authorized_for_organization ---


def test_client_authorized_for_its_own_organization() -> None:
    identity = GatewayClientIdentity(client_id="client-a", organization_id=ORG_A)
    require_client_authorized_for_organization(identity, ORG_A)  # does not raise


def test_client_rejected_for_a_different_organization() -> None:
    identity = GatewayClientIdentity(client_id="client-a", organization_id=ORG_A)
    with pytest.raises(GatewayClientAuthorizationError):
        require_client_authorized_for_organization(identity, ORG_B)


def test_auth_error_and_authorization_error_map_to_different_status_codes() -> None:
    assert GatewayClientAuthError("x").status_code == 401
    assert GatewayClientAuthorizationError("x").status_code == 403


# --- Settings validation for gateway_clients (AG-T004-style) ---


def test_default_settings_ship_one_development_client() -> None:
    settings = Settings()
    assert "agentguard-dev-client" in settings.gateway_clients


def test_placeholder_gateway_client_secret_is_allowed_in_development() -> None:
    settings = Settings.model_validate({"app_env": "development"})
    assert settings.gateway_clients["agentguard-dev-client"].secret.startswith("change-me")


@pytest.mark.parametrize("app_env", ["staging", "production"])
def test_placeholder_gateway_client_secret_is_rejected_outside_development(app_env: str) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"app_env": app_env})


def test_a_real_gateway_client_secret_is_valid_in_production() -> None:
    settings = Settings.model_validate(
        {
            "app_env": "production",
            "api_base_url": "https://api.example.com",
            "oidc_issuer_url": "https://keycloak.example.com/realms/agentguard",
            "fixture_rag_base_url": "https://fixture.example.com",
            "fixture_mcp_base_url": "https://fixture.example.com",
            "gateway_clients": {
                "prod-client": {"secret": "a-real-secret-value", "organization_id": str(ORG_A)}
            },
        }
    )
    assert settings.gateway_clients["prod-client"].secret == "a-real-secret-value"


def test_gateway_client_credential_requires_a_valid_uuid_organization_id() -> None:
    with pytest.raises(ValidationError):
        GatewayClientCredential.model_validate({"secret": "x", "organization_id": "not-a-uuid"})
