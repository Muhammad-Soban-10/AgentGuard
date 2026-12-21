"""AG-T028 evidence: HTTP-level coverage for `/v1/proxy/stream`, on top of
the generator-level cancellation/buffer-bound tests in
`test_streaming_proxy_service.py`."""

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
        "correlation_id": "corr-stream-e2e",
        "session_id": "sess-stream-e2e",
        "action_id": "act-stream-e2e",
        "event_type": "prompt",
        "payload": {"text": "stream me a short benign story"},
    }
    base.update(overrides)
    return base


def test_streaming_a_benign_prompt_returns_the_full_upstream_response() -> None:
    with client.stream(
        "POST", "/v1/proxy/stream", json=_envelope(), headers=_AUTH_HEADERS
    ) as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())

    assert body == "[fixture-upstream-response] stream me a short benign story"


def test_streaming_a_non_prompt_event_is_rejected() -> None:
    response = client.post(
        "/v1/proxy/stream",
        json=_envelope(event_type="tool_call", payload={"tool_name": "search", "arguments": {}}),
        headers=_AUTH_HEADERS,
    )
    assert response.status_code == 422


def test_streaming_without_credentials_is_rejected() -> None:
    response = client.post("/v1/proxy/stream", json=_envelope())
    assert response.status_code == 401
