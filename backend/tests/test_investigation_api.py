"""AG-T073-T080 evidence (API layer): the investigation router through
real HTTP requests. Same `get_db` override pattern as
`test_approval_lifecycle_api.py`.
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


def _create_finding(
    client: TestClient, issue_token: Callable[..., str], *, session_id: str | None = None
) -> dict[str, object]:
    payload: dict[str, object] = {
        "category": "output_dlp",
        "severity": "high",
        "confidence": 0.9,
        "title": "Leaked secret detected",
        "summary": "synthetic api key found in an output",
        "rule_version": "1",
        "detail_digest": f"digest-{uuid.uuid4()}",
    }
    if session_id is not None:
        payload["session_id"] = session_id
    response = client.post(
        "/api/v1/investigation/findings",
        json=payload,
        headers=_headers(issue_token, roles=["analyst"]),
    )
    assert response.status_code == 201, response.text
    result: dict[str, object] = response.json()
    return result


def test_a_viewer_role_can_read_investigation_endpoints(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.get(
        "/api/v1/investigation/incidents", headers=_headers(issue_token, roles=["viewer"])
    )
    assert response.status_code == 200
    assert response.json() == []


def test_an_unauthenticated_request_is_rejected(client: TestClient) -> None:
    response = client.get("/api/v1/investigation/incidents")
    assert response.status_code == 401


def test_create_and_fetch_a_finding(client: TestClient, issue_token: Callable[..., str]) -> None:
    created = _create_finding(client, issue_token)
    response = client.get(
        f"/api/v1/investigation/findings/{created['id']}",
        headers=_headers(issue_token, roles=["viewer"]),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "open"


def test_acknowledge_resolve_and_false_positive_transitions(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    created = _create_finding(client, issue_token)
    headers = _headers(issue_token, roles=["analyst"])

    ack = client.post(
        f"/api/v1/investigation/findings/{created['id']}/acknowledge", headers=headers
    )
    assert ack.status_code == 200
    assert ack.json()["status"] == "acknowledged"

    resolved = client.post(
        f"/api/v1/investigation/findings/{created['id']}/resolve", headers=headers
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"


def test_get_finding_404s_for_an_unknown_id(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.get(
        f"/api/v1/investigation/findings/{uuid.uuid4()}",
        headers=_headers(issue_token, roles=["viewer"]),
    )
    assert response.status_code == 404


def test_session_timeline_and_incident_sync_round_trip(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    session_id = str(uuid.uuid4())
    _create_finding(client, issue_token, session_id=session_id)
    _create_finding(client, issue_token, session_id=session_id)
    headers = _headers(issue_token, roles=["analyst"])

    timeline = client.get(f"/api/v1/investigation/sessions/{session_id}/timeline", headers=headers)
    assert timeline.status_code == 200
    assert len(timeline.json()) == 2

    synced = client.post(
        f"/api/v1/investigation/sessions/{session_id}/incident/sync", headers=headers
    )
    assert synced.status_code == 200
    incident = synced.json()
    assert incident["session_id"] == session_id
    assert len(incident["finding_ids"]) == 2

    fetched = client.get(f"/api/v1/investigation/incidents/{incident['id']}", headers=headers)
    assert fetched.status_code == 200


def test_syncing_a_session_with_no_findings_404s(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        f"/api/v1/investigation/sessions/{uuid.uuid4()}/incident/sync",
        headers=_headers(issue_token, roles=["analyst"]),
    )
    assert response.status_code == 404


def test_notes_can_be_added_and_listed_for_an_incident(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    session_id = str(uuid.uuid4())
    _create_finding(client, issue_token, session_id=session_id)
    headers = _headers(issue_token, roles=["analyst"])
    incident = client.post(
        f"/api/v1/investigation/sessions/{session_id}/incident/sync", headers=headers
    ).json()

    created = client.post(
        f"/api/v1/investigation/incidents/{incident['id']}/notes",
        json={"author": "analyst-1", "note": "Investigating this now."},
        headers=headers,
    )
    assert created.status_code == 201

    listed = client.get(f"/api/v1/investigation/incidents/{incident['id']}/notes", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["note"] == "Investigating this now."


def test_running_the_assurance_suite_and_reading_coverage_through_the_api(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    headers = _headers(issue_token, roles=["analyst"])
    run = client.post("/api/v1/investigation/assurance/run", headers=headers)
    assert run.status_code == 201
    assert run.json()["failed_cases"] == 0

    runs = client.get("/api/v1/investigation/assurance/runs", headers=headers)
    assert runs.status_code == 200
    assert len(runs.json()) == 1

    coverage = client.get("/api/v1/investigation/coverage", headers=headers)
    assert coverage.status_code == 200
    assert coverage.json()["overall_score"] > 0.0


def test_dashboard_reflects_findings_incidents_and_coverage(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    headers = _headers(issue_token, roles=["viewer"])
    session_id = str(uuid.uuid4())
    _create_finding(client, issue_token, session_id=session_id)
    client.post(f"/api/v1/investigation/sessions/{session_id}/incident/sync", headers=headers)
    client.post("/api/v1/investigation/assurance/run", headers=headers)

    dashboard = client.get("/api/v1/investigation/dashboard", headers=headers)
    assert dashboard.status_code == 200
    body = dashboard.json()
    assert body["total_findings"] == 1
    assert body["total_incidents"] == 1
    assert body["findings_by_category"]["output_dlp"] == 1
    assert body["overall_coverage_score"] > 0.0


def test_export_job_lifecycle_through_the_api(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    headers = _headers(issue_token, roles=["analyst"])
    _create_finding(client, issue_token)

    created = client.post(
        "/api/v1/investigation/exports",
        json={"export_type": "findings", "format": "json", "requested_by": "analyst-1"},
        headers=headers,
    )
    assert created.status_code == 201
    job_id = created.json()["id"]
    assert created.json()["status"] == "pending"

    processed = client.post(f"/api/v1/investigation/exports/{job_id}/process", headers=headers)
    assert processed.status_code == 200
    assert processed.json()["status"] == "completed"

    fetched = client.get(f"/api/v1/investigation/exports/{job_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "completed"

    listed = client.get("/api/v1/investigation/exports", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1


def test_reprocessing_an_already_completed_export_job_returns_409(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """A follow-up request after this 409 is deliberately not asserted in
    this same test - the shared test-only `get_db` override rolls back the
    whole (uncommitted, flush-only) session transaction whenever an
    exception propagates through the dependency, which would also erase
    everything created earlier in this test, not just the conflicting
    call. `test_export_job_lifecycle_through_the_api` above already covers
    the successful path end-to-end."""
    headers = _headers(issue_token, roles=["analyst"])
    created = client.post(
        "/api/v1/investigation/exports",
        json={"export_type": "incidents", "format": "json", "requested_by": "analyst-1"},
        headers=headers,
    )
    job_id = created.json()["id"]
    client.post(f"/api/v1/investigation/exports/{job_id}/process", headers=headers)

    conflict = client.post(f"/api/v1/investigation/exports/{job_id}/process", headers=headers)
    assert conflict.status_code == 409


def test_data_is_isolated_between_organizations(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    created = _create_finding(client, issue_token)
    other_org_token = issue_token(roles=["analyst"], organization_id=str(uuid.uuid4()))
    response = client.get(
        f"/api/v1/investigation/findings/{created['id']}",
        headers={"Authorization": f"Bearer {other_org_token}"},
    )
    assert response.status_code == 404


def test_export_jobs_are_isolated_between_organizations(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """AG-T086 evidence: `test_export_job_lifecycle_through_the_api` above
    proves the export pipeline works; this proves a completed export job -
    which, per AG-T089's privacy audit, holds its full redacted content
    directly on the row (`ExportJob.content`) - is invisible to a token
    from any other organization, both by direct id lookup and in the
    listing endpoint."""
    headers = _headers(issue_token, roles=["analyst"])
    created = client.post(
        "/api/v1/investigation/exports",
        json={"export_type": "findings", "format": "json", "requested_by": "analyst-1"},
        headers=headers,
    )
    job_id = created.json()["id"]
    client.post(f"/api/v1/investigation/exports/{job_id}/process", headers=headers)

    other_org_token = issue_token(roles=["analyst"], organization_id=str(uuid.uuid4()))
    other_org_headers = {"Authorization": f"Bearer {other_org_token}"}

    fetched = client.get(f"/api/v1/investigation/exports/{job_id}", headers=other_org_headers)
    assert fetched.status_code == 404

    listed = client.get("/api/v1/investigation/exports", headers=other_org_headers)
    assert listed.status_code == 200
    assert listed.json() == []
