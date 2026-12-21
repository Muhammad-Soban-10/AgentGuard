"""AG-T027 evidence: "End-to-end benign request test" - drives the real
`/v1/proxy` endpoint (auth -> body limit -> envelope -> payload schema ->
org authorization -> pre-hooks -> fixture upstream call -> post-hooks)
through the real FastAPI app, not just the underlying service functions
already covered by `test_proxy_service.py`."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.security.client_auth import CLIENT_ID_HEADER, CLIENT_SECRET_HEADER

client = TestClient(app)

_DEV_CLIENT_ID = "agentguard-dev-client"
_DEV_CLIENT = settings.gateway_clients[_DEV_CLIENT_ID]
_AUTH_HEADERS = {
    CLIENT_ID_HEADER: _DEV_CLIENT_ID,
    CLIENT_SECRET_HEADER: _DEV_CLIENT.secret,
}


def _envelope(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "organization_id": str(_DEV_CLIENT.organization_id),
        "correlation_id": "corr-e2e",
        "session_id": "sess-e2e",
        "action_id": "act-e2e",
        "event_type": "prompt",
        "payload": {"text": "what's a good, benign question to ask a model?"},
    }
    base.update(overrides)
    return base


def test_a_benign_prompt_request_succeeds_end_to_end() -> None:
    response = client.post("/v1/proxy", json=_envelope(), headers=_AUTH_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["correlation_id"] == "corr-e2e"
    assert body["session_id"] == "sess-e2e"
    assert body["action_id"] == "act-e2e"
    assert body["decision"] == "OBSERVE_ONLY"
    assert "what's a good, benign question to ask a model?" in body["upstream_output"]
    assert len(body["pre_hook_results"]) == 1
    assert len(body["post_hook_results"]) == 1
    assert len(body["trace_id"]) == 32


def test_missing_client_credentials_is_rejected_before_the_body_is_even_parsed() -> None:
    response = client.post("/v1/proxy", json={"not": "a valid envelope at all"})
    assert response.status_code == 401


def test_wrong_client_secret_is_rejected() -> None:
    response = client.post(
        "/v1/proxy",
        json=_envelope(),
        headers={CLIENT_ID_HEADER: _DEV_CLIENT_ID, CLIENT_SECRET_HEADER: "wrong-secret"},
    )
    assert response.status_code == 401


def test_organization_mismatch_between_client_and_envelope_is_rejected() -> None:
    response = client.post(
        "/v1/proxy",
        json=_envelope(organization_id="22222222-2222-4222-8222-222222222222"),
        headers=_AUTH_HEADERS,
    )
    assert response.status_code == 403


def test_malformed_envelope_is_rejected_as_a_client_error() -> None:
    response = client.post(
        "/v1/proxy",
        json=_envelope(event_type="not-a-real-event-type"),
        headers=_AUTH_HEADERS,
    )
    assert response.status_code == 422


def test_payload_that_does_not_match_its_event_type_schema_is_rejected() -> None:
    response = client.post(
        "/v1/proxy",
        json=_envelope(payload={"tool_name": "search"}),  # a tool_call shape, not prompt
        headers=_AUTH_HEADERS,
    )
    assert response.status_code == 422


def test_a_non_prompt_benign_event_succeeds_with_no_upstream_call() -> None:
    response = client.post(
        "/v1/proxy",
        json=_envelope(
            event_type="tool_call",
            payload={"tool_name": "search", "arguments": {"query": "benign lookup"}},
        ),
        headers=_AUTH_HEADERS,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["upstream_output"] is None
    assert len(body["pre_hook_results"]) == 1
    assert len(body["post_hook_results"]) == 0


def test_oversize_body_is_rejected_with_413_before_any_json_or_schema_validation() -> None:
    envelope = _envelope(payload={"text": "x" * (settings.gateway_max_body_bytes + 1)})
    response = client.post("/v1/proxy", json=envelope, headers=_AUTH_HEADERS)
    assert response.status_code == 413
