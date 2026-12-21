"""AG-T020 evidence: generic JSON/CSV registry import HTTP endpoint."""

from __future__ import annotations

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
    issue_token: Callable[..., str], *, organization_id: str = ORG_ID
) -> dict[str, str]:
    token = issue_token(roles=["admin"], organization_id=organization_id)
    return {"Authorization": f"Bearer {token}"}


def test_json_import_reports_created_updated_and_failed(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    content = """
    [
        {"external_id": "sys-1", "source_namespace": "fixture", "name": "Support Copilot",
         "purpose": "Answer tickets", "environment": "production", "owner": "team-a@example.test"},
        {"external_id": "sys-2", "source_namespace": "fixture", "name": "Bad System",
         "purpose": "p", "environment": "not-a-real-environment", "owner": "team-a@example.test"}
    ]
    """
    response = client.post(
        "/api/v1/registry/import",
        json={"entity_type": "ai_system", "format": "json", "content": content},
        headers=_admin_headers(issue_token),
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["created"]) == 1
    assert len(body["failed"]) == 1
    assert body["failed"][0]["row_index"] == 1


def test_reimporting_the_same_csv_updates_instead_of_duplicating(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    csv_content = (
        "external_id,source_namespace,name,purpose,environment,owner\n"
        "sys-1,fixture,Support Copilot,Answer tickets,production,team-a@example.test\n"
    )
    first = client.post(
        "/api/v1/registry/import",
        json={"entity_type": "ai_system", "format": "csv", "content": csv_content},
        headers=_admin_headers(issue_token),
    ).json()
    assert len(first["created"]) == 1

    second = client.post(
        "/api/v1/registry/import",
        json={"entity_type": "ai_system", "format": "csv", "content": csv_content},
        headers=_admin_headers(issue_token),
    ).json()
    assert second["created"] == []
    assert len(second["updated"]) == 1
    assert second["updated"][0] == first["created"][0]

    listed = client.get("/api/v1/registry/ai-systems", headers=_admin_headers(issue_token)).json()
    assert len(listed["items"]) == 1
    assert listed["total"] == 1


def test_import_with_an_unknown_entity_type_is_422(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        "/api/v1/registry/import",
        json={"entity_type": "not_a_real_entity", "format": "json", "content": "[]"},
        headers=_admin_headers(issue_token),
    )
    assert response.status_code == 422


def test_import_with_malformed_json_is_422(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        "/api/v1/registry/import",
        json={"entity_type": "ai_system", "format": "json", "content": "not json"},
        headers=_admin_headers(issue_token),
    )
    assert response.status_code == 422


def test_import_is_forbidden_for_non_admin_roles(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    token = issue_token(roles=["viewer"], organization_id=ORG_ID)
    response = client.post(
        "/api/v1/registry/import",
        json={"entity_type": "ai_system", "format": "json", "content": "[]"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403


def test_unauthenticated_import_is_401(client: TestClient) -> None:
    response = client.post(
        "/api/v1/registry/import",
        json={"entity_type": "ai_system", "format": "json", "content": "[]"},
    )
    assert response.status_code == 401


def test_the_same_external_id_imported_by_two_organizations_creates_two_independent_rows(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """AG-T086 evidence: the idempotency lookup this service does by
    `source_record_id` (built from `external_id` + `source_namespace`,
    per this module's own docstring) must itself be organization-scoped -
    otherwise org B importing a row with the same `external_id` an org A
    admin already imported would silently *update org A's row* instead of
    creating org B's own, which would be a real cross-tenant data
    corruption bug, not just a read-side leak."""
    csv_content = (
        "external_id,source_namespace,name,purpose,environment,owner\n"
        "sys-shared,fixture,Support Copilot,Answer tickets,production,team@example.test\n"
    )

    org_a_result = client.post(
        "/api/v1/registry/import",
        json={"entity_type": "ai_system", "format": "csv", "content": csv_content},
        headers=_admin_headers(issue_token, organization_id=ORG_ID),
    ).json()
    assert len(org_a_result["created"]) == 1

    org_b_result = client.post(
        "/api/v1/registry/import",
        json={"entity_type": "ai_system", "format": "csv", "content": csv_content},
        headers=_admin_headers(issue_token, organization_id=OTHER_ORG_ID),
    ).json()
    # Org B's import must be its own *creation*, not an update of org A's
    # row - if the lookup weren't organization-scoped, this would show up
    # in `updated` instead of `created`, and the ids below would collide.
    assert len(org_b_result["created"]) == 1
    assert org_b_result["updated"] == []
    assert org_a_result["created"][0] != org_b_result["created"][0]

    org_a_listing = client.get(
        "/api/v1/registry/ai-systems", headers=_admin_headers(issue_token, organization_id=ORG_ID)
    ).json()
    org_b_listing = client.get(
        "/api/v1/registry/ai-systems",
        headers=_admin_headers(issue_token, organization_id=OTHER_ORG_ID),
    ).json()
    assert [row["id"] for row in org_a_listing["items"]] == [org_a_result["created"][0]]
    assert [row["id"] for row in org_b_listing["items"]] == [org_b_result["created"][0]]
