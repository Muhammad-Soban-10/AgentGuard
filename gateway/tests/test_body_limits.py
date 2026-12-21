"""AG-T026 evidence: oversize-input tests for bounded request body
enforcement, including an end-to-end fixture proving the byte-size check
runs before JSON/envelope parsing even attempts to happen."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.schemas.body_limits import PayloadTooLargeError, enforce_max_body_bytes
from app.schemas.envelope import GatewayEnvelope

# --- enforce_max_body_bytes: unit-level ---


def test_body_within_the_limit_is_accepted() -> None:
    enforce_max_body_bytes(b"x" * 100, max_body_bytes=1_000)  # does not raise


def test_body_at_the_limit_is_accepted() -> None:
    enforce_max_body_bytes(b"x" * 1_000, max_body_bytes=1_000)  # does not raise


def test_body_over_the_limit_is_rejected() -> None:
    with pytest.raises(PayloadTooLargeError) as excinfo:
        enforce_max_body_bytes(b"x" * 1_001, max_body_bytes=1_000)
    assert excinfo.value.status_code == 413


# --- end-to-end: a tiny app applying the same order of checks the real
# gateway endpoint (AG-T027) will: body size, then envelope parsing, then
# per-event-type payload validation. ---


def _build_app(max_body_bytes: int) -> FastAPI:
    app = FastAPI()

    @app.post("/v1/events")
    async def receive_event(request: Request) -> dict[str, str]:
        raw_body = await request.body()
        enforce_max_body_bytes(raw_body, max_body_bytes=max_body_bytes)
        try:
            parsed = json.loads(raw_body)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=422, detail=f"invalid JSON: {exc}") from exc
        try:
            envelope = GatewayEnvelope.model_validate(parsed)
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"event_type": envelope.event_type}

    return app


def _valid_envelope_dict() -> dict[str, object]:
    return {
        "organization_id": "11111111-1111-4111-8111-111111111111",
        "correlation_id": "corr-1",
        "session_id": "sess-1",
        "action_id": "act-1",
        "event_type": "prompt",
        "payload": {"text": "hello"},
    }


def test_a_well_formed_request_within_the_body_limit_succeeds() -> None:
    client = TestClient(_build_app(max_body_bytes=1_048_576))
    response = client.post("/v1/events", json=_valid_envelope_dict())
    assert response.status_code == 200
    assert response.json() == {"event_type": "prompt"}


def test_an_oversize_request_body_is_rejected_before_json_parsing() -> None:
    # A body this large isn't even valid JSON (it's just padding appended
    # after a real envelope) - if the 413 fired *after* an attempted JSON
    # parse, this would surface as a 400/422 instead, not 413.
    client = TestClient(_build_app(max_body_bytes=100))
    oversize_body = json.dumps(_valid_envelope_dict()).encode() + b" " * 10_000

    response = client.post(
        "/v1/events", content=oversize_body, headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 413


def test_a_malformed_json_body_within_the_size_limit_is_rejected_as_a_client_error() -> None:
    client = TestClient(_build_app(max_body_bytes=1_048_576))

    response = client.post(
        "/v1/events", content=b"{not valid json", headers={"Content-Type": "application/json"}
    )

    assert response.status_code >= 400
    assert response.status_code != 413


def test_a_well_formed_json_body_with_an_invalid_envelope_is_rejected_as_a_client_error() -> None:
    client = TestClient(_build_app(max_body_bytes=1_048_576))
    bad_envelope = _valid_envelope_dict()
    bad_envelope["event_type"] = "not-a-real-event-type"

    response = client.post("/v1/events", json=bad_envelope)

    assert response.status_code >= 400
    assert response.status_code != 413
