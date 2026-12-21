"""Spec §5.5 evidence: every failure path returns the one standard error
envelope, with a stable code and a request id - not FastAPI's default
`{"detail": ...}`.

Covers each handler `install_error_handlers` registers: validation failures,
`HTTPException`s raised by routers, authentication and authorization
denials, and database constraint violations. The unhandled-exception handler
is exercised through a route added to the real app for this test, because
provoking a genuine unhandled error through an existing endpoint would mean
first introducing a bug to trigger.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import (
    CODE_CONFLICT,
    CODE_INTERNAL_ERROR,
    CODE_NOT_FOUND,
    CODE_PERMISSION_DENIED,
    CODE_UNAUTHENTICATED,
    CODE_VALIDATION_ERROR,
)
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
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.pop(get_db, None)


def _headers(issue_token: Callable[..., str], *, roles: list[str]) -> dict[str, str]:
    return {"Authorization": f"Bearer {issue_token(roles=roles, organization_id=ORG_ID)}"}


def _assert_envelope(body: dict[str, object], *, code: str) -> dict[str, object]:
    """Every error response must be exactly `{"error": {...}}` with the four
    §5.5 fields - no extra top-level keys, no missing request id."""
    assert set(body) == {"error"}
    error = body["error"]
    assert isinstance(error, dict)
    assert set(error) == {"code", "message", "request_id", "details"}
    assert error["code"] == code
    assert isinstance(error["message"], str) and error["message"]
    assert isinstance(error["details"], list)
    # A request id a user can quote back to an operator - never the "-"
    # placeholder, which would mean the middleware failed to bind one.
    request_id = error["request_id"]
    assert isinstance(request_id, str)
    uuid.UUID(request_id)
    return error


def test_validation_failure_returns_the_envelope_with_field_details(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        "/api/v1/registry/ai-systems",
        json={"name": "Bad", "purpose": "p", "environment": "not-an-environment"},
        headers=_headers(issue_token, roles=["admin"]),
    )

    assert response.status_code == 422
    error = _assert_envelope(response.json(), code=CODE_VALIDATION_ERROR)
    details = error["details"]
    assert isinstance(details, list) and details
    # Each detail names the offending field and a reason, per §5.5's
    # `[{"field": "optional", "reason": "validation reason"}]`.
    assert {"field", "reason"} <= set(details[0])
    assert any(detail["field"] == "environment" for detail in details)


def test_unauthenticated_request_returns_the_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/registry/ai-systems")
    assert response.status_code == 401
    _assert_envelope(response.json(), code=CODE_UNAUTHENTICATED)


def test_permission_denied_returns_the_envelope(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.post(
        "/api/v1/registry/ai-systems",
        json={
            "name": "Blocked",
            "purpose": "p",
            "environment": "production",
            "owner": "a@example.test",
        },
        headers=_headers(issue_token, roles=["viewer"]),
    )
    assert response.status_code == 403
    _assert_envelope(response.json(), code=CODE_PERMISSION_DENIED)


def test_not_found_returns_the_envelope(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    response = client.get(
        f"/api/v1/registry/ai-systems/{uuid.uuid4()}",
        headers=_headers(issue_token, roles=["admin"]),
    )
    assert response.status_code == 404
    _assert_envelope(response.json(), code=CODE_NOT_FOUND)


def test_integrity_error_returns_a_conflict_envelope_without_leaking_sql(
    client: TestClient, issue_token: Callable[..., str]
) -> None:
    """A duplicate per-organization name violates a database constraint. The
    response must be a 409 in the standard envelope, and must not echo the
    driver's message, which names tables and constraints."""
    payload = {
        "name": "Duplicate System",
        "purpose": "p",
        "environment": "production",
        "owner": "a@example.test",
    }
    headers = _headers(issue_token, roles=["admin"])

    first = client.post("/api/v1/registry/ai-systems", json=payload, headers=headers)
    assert first.status_code == 201

    second = client.post("/api/v1/registry/ai-systems", json=payload, headers=headers)
    assert second.status_code == 409
    error = _assert_envelope(second.json(), code=CODE_CONFLICT)
    message = error["message"]
    assert isinstance(message, str)
    lowered = message.lower()
    for leak in ("unique", "constraint", "sqlite", "psycopg", "insert into", "uq_"):
        assert leak not in lowered, f"error message leaked {leak!r}: {message}"


def test_every_error_response_carries_a_request_id_header(client: TestClient) -> None:
    """The envelope's `request_id` is also returned as a header, so a client
    can correlate even for a response it could not parse."""
    response = client.get("/api/v1/registry/ai-systems")
    assert response.headers["x-request-id"]
    assert response.json()["error"]["request_id"] == response.headers["x-request-id"]


def test_request_ids_are_unique_per_request(client: TestClient) -> None:
    first = client.get("/api/v1/registry/ai-systems").json()["error"]["request_id"]
    second = client.get("/api/v1/registry/ai-systems").json()["error"]["request_id"]
    assert first != second


def test_a_caller_cannot_choose_its_own_request_id(client: TestClient) -> None:
    """Unlike the correlation id (which the gateway legitimately supplies),
    the request id is always server-assigned - otherwise two clients could
    make their errors indistinguishable in an operator's logs."""
    response = client.get(
        "/api/v1/registry/ai-systems", headers={"X-Request-Id": "attacker-chosen"}
    )
    assert response.json()["error"]["request_id"] != "attacker-chosen"


def test_unhandled_exception_returns_a_safe_internal_error_envelope(
    client: TestClient,
) -> None:
    """The last-resort handler must return the envelope with a generic
    message - never a traceback or the exception's own text, which can carry
    internal detail."""

    @app.get("/api/v1/__test_only_boom", include_in_schema=False)
    async def _boom() -> None:
        raise RuntimeError("database password is hunter2")

    try:
        response = client.get("/api/v1/__test_only_boom")
        assert response.status_code == 500
        error = _assert_envelope(response.json(), code=CODE_INTERNAL_ERROR)
        assert "hunter2" not in str(error)
        assert "RuntimeError" not in str(error)
    finally:
        app.router.routes = [
            route
            for route in app.router.routes
            if getattr(route, "path", None) != "/api/v1/__test_only_boom"
        ]
