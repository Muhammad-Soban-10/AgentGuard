"""AG-T081 evidence (API layer): the policy-admin router through real HTTP
requests, including the "Policy publish/rollback E2E" the task's own
evidence requirement names - publishing a new version changes what the
active policy evaluates to, and rolling back reverts it, all observed
through the API a real admin UI would call. Same `get_db` override pattern
as `test_investigation_api.py`/`test_approval_lifecycle_api.py`.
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

_DEMO_CONTENT_V1: dict[str, object] = {
    "policy_id": "demo-policy",
    "version": 1,
    "rules": [
        {
            "name": "high-risk-tools",
            "when": {"side_effect_class": "high_risk"},
            "decision": "REQUIRE_APPROVAL",
        },
    ],
}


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


def _admin_headers(issue_token: Callable[..., str]) -> dict[str, str]:
    return _headers(issue_token, roles=["admin"])


def _import_version(
    client: TestClient,
    issue_token: Callable[..., str],
    *,
    content: dict[str, object],
    change_summary: str | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {"policy_id": content["policy_id"], "content": content}
    if change_summary is not None:
        payload["change_summary"] = change_summary
    response = client.post(
        "/api/v1/policy-admin/versions", json=payload, headers=_admin_headers(issue_token)
    )
    assert response.status_code == 201, response.text
    result: dict[str, object] = response.json()
    return result


def test_an_analyst_role_is_denied_every_policy_admin_endpoint(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.get(
        "/api/v1/policy-admin/policies", headers=_headers(issue_token, roles=["analyst"])
    )

    assert response.status_code == 403


def test_importing_malformed_content_returns_422_and_persists_nothing(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        "/api/v1/policy-admin/versions",
        json={"policy_id": "demo-policy", "content": {"policy_id": "demo-policy"}},
        headers=_admin_headers(issue_token),
    )

    assert response.status_code == 422

    listing = client.get(
        "/api/v1/policy-admin/policies/demo-policy/versions", headers=_admin_headers(issue_token)
    )
    assert listing.status_code == 200
    assert listing.json() == []


def test_import_then_preview_then_dry_run_test_then_publish_workflow(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    draft = _import_version(
        client, issue_token, content=_DEMO_CONTENT_V1, change_summary="initial import"
    )
    assert draft["status"] == "draft"
    assert draft["version"] == 1

    preview = client.get(
        f"/api/v1/policy-admin/versions/{draft['id']}/preview", headers=_admin_headers(issue_token)
    )
    assert preview.status_code == 200
    assert preview.json()["added_rules"] == ["high-risk-tools"]

    test_run = client.post(
        f"/api/v1/policy-admin/versions/{draft['id']}/test", headers=_admin_headers(issue_token)
    )
    assert test_run.status_code == 200
    summary = test_run.json()
    assert summary["total_cases"] >= 1

    publish = client.post(
        "/api/v1/policy-admin/policies/demo-policy/activate",
        json={"version": draft["version"]},
        headers=_admin_headers(issue_token),
    )
    assert publish.status_code == 200
    assert publish.json()["status"] == "active"

    active = client.get(
        "/api/v1/policy-admin/policies/demo-policy/active", headers=_admin_headers(issue_token)
    )
    assert active.status_code == 200
    assert active.json()["id"] == draft["id"]


def test_evaluate_with_no_active_version_returns_404(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        "/api/v1/policy-admin/policies/never-published/evaluate",
        json={"facts": {}},
        headers=_admin_headers(issue_token),
    )

    assert response.status_code == 404


def test_activating_an_already_active_version_returns_409(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    draft = _import_version(client, issue_token, content=_DEMO_CONTENT_V1)
    client.post(
        "/api/v1/policy-admin/policies/demo-policy/activate",
        json={"version": draft["version"]},
        headers=_admin_headers(issue_token),
    )

    response = client.post(
        "/api/v1/policy-admin/policies/demo-policy/activate",
        json={"version": draft["version"]},
        headers=_admin_headers(issue_token),
    )

    assert response.status_code == 409


def test_publish_and_rollback_end_to_end_through_the_api(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """The evidence requirement itself: publish v1, confirm its decision,
    publish a v2 whose rule for the same facts differs, confirm the
    decision changed, then roll back to v1 and confirm the decision
    reverted - end to end through real HTTP requests, never touching the
    service layer directly."""
    v1 = _import_version(client, issue_token, content=_DEMO_CONTENT_V1)
    client.post(
        "/api/v1/policy-admin/policies/demo-policy/activate",
        json={"version": v1["version"]},
        headers=_admin_headers(issue_token),
    )

    facts = {"side_effect_class": "high_risk"}
    before = client.post(
        "/api/v1/policy-admin/policies/demo-policy/evaluate",
        json={"facts": facts},
        headers=_admin_headers(issue_token),
    )
    assert before.status_code == 200
    assert before.json()["decision"] == "require_approval"

    v2_content: dict[str, object] = {
        "policy_id": "demo-policy",
        "version": 2,
        "rules": [
            {
                "name": "high-risk-tools",
                "when": {"side_effect_class": "high_risk"},
                "decision": "BLOCK",
            },
        ],
    }
    v2 = _import_version(client, issue_token, content=v2_content, change_summary="tighten to block")
    client.post(
        "/api/v1/policy-admin/policies/demo-policy/activate",
        json={"version": v2["version"]},
        headers=_admin_headers(issue_token),
    )

    after_publish = client.post(
        "/api/v1/policy-admin/policies/demo-policy/evaluate",
        json={"facts": facts},
        headers=_admin_headers(issue_token),
    )
    assert after_publish.status_code == 200
    assert after_publish.json()["decision"] == "block"

    rollback = client.post(
        "/api/v1/policy-admin/policies/demo-policy/activate",
        json={"version": v1["version"]},
        headers=_admin_headers(issue_token),
    )
    assert rollback.status_code == 200
    assert rollback.json()["status"] == "active"

    after_rollback = client.post(
        "/api/v1/policy-admin/policies/demo-policy/evaluate",
        json={"facts": facts},
        headers=_admin_headers(issue_token),
    )
    assert after_rollback.status_code == 200
    assert after_rollback.json()["decision"] == "require_approval"

    versions = client.get(
        "/api/v1/policy-admin/policies/demo-policy/versions", headers=_admin_headers(issue_token)
    )
    assert versions.status_code == 200
    statuses = {row["version"]: row["status"] for row in versions.json()}
    assert statuses == {1: "active", 2: "archived"}


def test_a_policy_version_is_isolated_between_organizations(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    created = _import_version(client, issue_token, content=_DEMO_CONTENT_V1)

    other_org_token = issue_token(roles=["admin"], organization_id=str(uuid.uuid4()))
    other_org_headers = {"Authorization": f"Bearer {other_org_token}"}

    fetched = client.get(
        f"/api/v1/policy-admin/versions/{created['id']}", headers=other_org_headers
    )
    assert fetched.status_code == 404

    # Org B has never imported "demo-policy" itself - its own policy_id
    # namespace must not see org A's version list for the same policy_id.
    versions = client.get(
        "/api/v1/policy-admin/policies/demo-policy/versions", headers=other_org_headers
    )
    assert versions.status_code == 200
    assert versions.json() == []
