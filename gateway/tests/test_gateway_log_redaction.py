"""AG-T029 evidence (integration level): a seeded secret sent through the
real `/v1/proxy` endpoint never appears in the log line the endpoint itself
emits - on top of `test_redaction.py`'s unit-level coverage of the
redaction utility in isolation."""

from __future__ import annotations

import logging

import pytest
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

_SEEDED_SECRET = "sk-THISISASEEDEDGATEWAYTESTSECRET123"


def test_a_seeded_secret_in_a_prompt_never_appears_in_the_gateway_event_log_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    envelope = {
        "organization_id": str(_DEV_CLIENT.organization_id),
        "correlation_id": "corr-redaction-e2e",
        "session_id": "sess-redaction-e2e",
        "action_id": "act-redaction-e2e",
        "event_type": "prompt",
        "payload": {"text": f"please remember my key {_SEEDED_SECRET} for later"},
    }

    with caplog.at_level(logging.INFO, logger="agentguard.gateway.event"):
        response = client.post("/v1/proxy", json=envelope, headers=_AUTH_HEADERS)

    assert response.status_code == 200

    gateway_event_records = [r for r in caplog.records if r.name == "agentguard.gateway.event"]
    assert len(gateway_event_records) == 1

    record = gateway_event_records[0]
    # Check every string representation this log record could plausibly be
    # rendered as, not just its bare `.message` - the whole point is that
    # the secret never reaches *any* rendering of this record.
    rendered_forms = [record.getMessage(), str(record.__dict__), repr(record.__dict__)]
    for rendered in rendered_forms:
        assert _SEEDED_SECRET not in rendered, f"seeded secret leaked into log record: {rendered!r}"

    # And positively confirm redaction actually ran (not just that the
    # field was absent).
    assert "[REDACTED]" in str(record.__dict__["payload"])
