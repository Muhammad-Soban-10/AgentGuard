"""AG-T006: FastAPI auth dependencies (positive and negative).

`get_organization_context` no longer trusts a raw header (that was AG-T005's
interim behavior); it now requires a verified bearer token and derives the
organization from the token's claim. See test_whoami_endpoint.py for the
full request-level (TestClient) exercise of the same wiring.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.api.deps import get_current_principal, get_organization_context

# Matches the `issue_token` fixture's default (backend/tests/conftest.py).
DEMO_ORGANIZATION_ID = "11111111-1111-4111-8111-111111111111"


def _credentials(token: str) -> HTTPAuthorizationCredentials:
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def test_get_current_principal_with_valid_token(issue_token: Callable[..., str]) -> None:
    token = issue_token(subject="user-1", roles=["viewer"])

    principal = get_current_principal(_credentials(token))

    assert principal.subject == "user-1"
    assert principal.organization_id == uuid.UUID(DEMO_ORGANIZATION_ID)


def test_get_current_principal_without_credentials_raises_401() -> None:
    with pytest.raises(HTTPException) as excinfo:
        get_current_principal(None)
    assert excinfo.value.status_code == 401


def test_get_current_principal_with_invalid_token_raises_401(
    issue_token: Callable[..., str],
) -> None:
    issue_token()  # arms the JWKS monkeypatch
    with pytest.raises(HTTPException) as excinfo:
        get_current_principal(_credentials("not-a-jwt"))
    assert excinfo.value.status_code == 401


def test_get_current_principal_with_expired_token_raises_401(
    issue_token: Callable[..., str],
) -> None:
    token = issue_token(expires_in=-60)
    with pytest.raises(HTTPException) as excinfo:
        get_current_principal(_credentials(token))
    assert excinfo.value.status_code == 401


def test_get_organization_context_derives_from_principal(issue_token: Callable[..., str]) -> None:
    token = issue_token()
    principal = get_current_principal(_credentials(token))

    ctx = get_organization_context(principal, None)

    assert ctx.organization_id == uuid.UUID(DEMO_ORGANIZATION_ID)
    assert ctx.workspace_id is None


def test_get_organization_context_accepts_a_valid_workspace_header(
    issue_token: Callable[..., str],
) -> None:
    token = issue_token()
    principal = get_current_principal(_credentials(token))
    workspace_id = uuid.uuid4()

    ctx = get_organization_context(principal, str(workspace_id))

    assert ctx.workspace_id == workspace_id


def test_get_organization_context_rejects_a_malformed_workspace_header(
    issue_token: Callable[..., str],
) -> None:
    token = issue_token()
    principal = get_current_principal(_credentials(token))

    with pytest.raises(HTTPException) as excinfo:
        get_organization_context(principal, "not-a-uuid")
    assert excinfo.value.status_code == 400
