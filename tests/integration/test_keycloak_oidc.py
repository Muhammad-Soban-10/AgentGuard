"""AG-T084 evidence: `app.security.oidc.verify_token` (AG-T006) against a
real, running Keycloak instance - not the monkeypatched fake JWKS client
`backend/tests/test_security_oidc.py` uses for its (already thorough)
positive/negative unit coverage.

That existing suite monkeypatches `_get_jwk_client` entirely, so it never
exercises the two real HTTP calls `verify_token` actually depends on in
production: OIDC discovery (`GET /.well-known/openid-configuration`) and
JWKS fetch (`GET <jwks_uri>`), nor does it prove the demo realm shipped in
`deployments/keycloak/agentguard-dev-realm.json` (AG-T006's own evidence
artifact) is actually loadable and issues tokens `verify_token` accepts -
including the `organization_id` attribute mapper and `agentguard-api`
audience mapper AgentGuard's authorization layer depends on. This file
closes that gap: it runs the real Resource Owner Password Credentials grant
against a real Keycloak, then feeds the real, RS256-signed token it gets
back through the real signature/issuer/audience verification path.

Requires a Keycloak reachable at `AGENTGUARD_TEST_KEYCLOAK_URL` (default
`http://localhost:8080`) with the `agentguard-dev` realm imported - what
`docker compose up -d keycloak` (this repo's `docker-compose.yml`) already
provides, and what CI's `integration-profile` job (`.github/workflows/
ci.yml`) starts before running this file. Skips with a clear message,
rather than failing, when no Keycloak is reachable - the same "an
integration test degrades gracefully when its dependency isn't up, instead
of blocking unrelated local work" posture `backend/tests/conftest.py`'s
`s3_client`/redis fixtures already take for their own optional services.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import settings  # noqa: E402
from app.security import oidc as oidc_module  # noqa: E402
from app.security.oidc import TokenValidationError, verify_token  # noqa: E402

KEYCLOAK_BASE_URL = os.environ.get("AGENTGUARD_TEST_KEYCLOAK_URL", "http://localhost:8080")
REALM = "agentguard-dev"
ISSUER_URL = f"{KEYCLOAK_BASE_URL}/realms/{REALM}"
TOKEN_URL = f"{ISSUER_URL}/protocol/openid-connect/token"
DISCOVERY_URL = f"{ISSUER_URL}/.well-known/openid-configuration"
CLIENT_ID = "agentguard-ui"
DEMO_PASSWORD = "demo-change-me"

DEMO_USERS: dict[str, str] = {
    "demo-viewer": "viewer",
    "demo-analyst": "analyst",
    "demo-approver": "approver",
    "demo-admin": "admin",
}


def _keycloak_reachable() -> bool:
    try:
        response = httpx.get(DISCOVERY_URL, timeout=2.0)
        return response.status_code == 200
    except httpx.HTTPError:
        return False


pytestmark = pytest.mark.skipif(
    not _keycloak_reachable(),
    reason=(
        f"no Keycloak with the '{REALM}' realm reachable at {KEYCLOAK_BASE_URL} - "
        "run `docker compose up -d keycloak` (waits ~20s to import the realm) "
        "or set AGENTGUARD_TEST_KEYCLOAK_URL to point at one"
    ),
)


@pytest.fixture
def real_oidc_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the real settings singleton at this real Keycloak instead of
    the docker-compose-network hostname (`http://keycloak:8080/...`) the
    default config assumes, and clear the module's discovery/JWKS caches so
    each test performs its own real HTTP discovery rather than reusing a
    result cached under a different issuer URL from an earlier test run in
    this same process."""
    monkeypatch.setattr(settings, "oidc_issuer_url", ISSUER_URL)
    monkeypatch.setattr(oidc_module, "_discovery_cache", {})
    monkeypatch.setattr(oidc_module, "_jwk_clients", {})


def _password_grant_token(username: str, password: str = DEMO_PASSWORD) -> str:
    response = httpx.post(
        TOKEN_URL,
        data={
            "client_id": CLIENT_ID,
            "grant_type": "password",
            "username": username,
            "password": password,
        },
        timeout=5.0,
    )
    response.raise_for_status()
    token: str = response.json()["access_token"]
    return token


@pytest.mark.parametrize(("username", "role"), sorted(DEMO_USERS.items()))
def test_a_real_password_grant_token_for_each_demo_user_is_verified(
    real_oidc_settings: None, username: str, role: str
) -> None:
    token = _password_grant_token(username)

    claims = verify_token(token)

    assert claims["preferred_username"] == username
    assert claims["realm_access"]["roles"] == [role]
    assert claims["organization_id"] == "11111111-1111-4111-8111-111111111111"
    assert claims["aud"] == "agentguard-api"
    assert claims["iss"] == ISSUER_URL


def test_a_real_token_is_rejected_when_the_configured_audience_does_not_match(
    real_oidc_settings: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = _password_grant_token("demo-admin")
    monkeypatch.setattr(settings, "oidc_api_audience", "some-other-api")

    with pytest.raises(TokenValidationError, match="audience"):
        verify_token(token)


def test_a_real_token_is_rejected_against_a_differently_configured_issuer(
    real_oidc_settings: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The signing key still resolves (same Keycloak, same realm's JWKS),
    but the token's own `iss` claim no longer matches what `verify_token`
    is configured to require - proving issuer pinning, not just signature
    checking, is enforced against a real token."""
    token = _password_grant_token("demo-admin")
    monkeypatch.setattr(settings, "oidc_issuer_url", ISSUER_URL + "-typo")

    with pytest.raises(TokenValidationError):
        verify_token(token)
