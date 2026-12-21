"""AG-T006 evidence: OIDC login/API tests for viewer, analyst, approver, admin.

Exercises the full request path through `/api/v1/whoami` (auth dependency +
role mapping + endpoint) rather than calling internals directly, for each of
the four project roles, plus the negative cases (no token, invalid token).
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@pytest.mark.parametrize("role", ["viewer", "analyst", "approver", "admin"])
def test_whoami_succeeds_for_each_project_role(role: str, issue_token: Callable[..., str]) -> None:
    token = issue_token(subject=f"demo-{role}", roles=[role])

    response = client.get("/api/v1/whoami", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    body = response.json()
    assert body["subject"] == f"demo-{role}"
    assert body["roles"] == [role]
    assert body["organization_id"] == "11111111-1111-4111-8111-111111111111"


def test_whoami_reflects_multiple_roles_on_one_token(issue_token: Callable[..., str]) -> None:
    token = issue_token(subject="demo-multi", roles=["viewer", "approver"])

    response = client.get("/api/v1/whoami", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json()["roles"] == ["approver", "viewer"]


def test_whoami_without_a_token_is_rejected() -> None:
    response = client.get("/api/v1/whoami")
    assert response.status_code == 401


def test_whoami_with_an_invalid_token_is_rejected(issue_token: Callable[..., str]) -> None:
    issue_token()  # arms the JWKS monkeypatch
    response = client.get("/api/v1/whoami", headers={"Authorization": "Bearer not-a-real-token"})
    assert response.status_code == 401


def test_whoami_with_an_expired_token_is_rejected(issue_token: Callable[..., str]) -> None:
    token = issue_token(expires_in=-60)
    response = client.get("/api/v1/whoami", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
