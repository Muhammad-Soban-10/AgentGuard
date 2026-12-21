"""AG-T010 evidence: Prometheus metrics wiring for the backend API service."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.metrics import metrics_payload, record_http_request
from app.main import app


def test_metrics_payload_reflects_recorded_requests() -> None:
    record_http_request("backend-test", "GET", "/example", 200, 0.01)

    payload, content_type = metrics_payload()
    text = payload.decode()

    assert "text/plain" in content_type
    assert 'agentguard_http_requests_total{method="GET"' in text
    assert "agentguard_http_request_duration_seconds" in text


def test_metrics_endpoint_is_served_by_the_real_app() -> None:
    client = TestClient(app)
    client.get("/health/live")

    response = client.get("/metrics")

    assert response.status_code == 200
    assert "agentguard_http_requests_total" in response.text
    # The health check made just before this request should itself already
    # be reflected, since the middleware records metrics before the
    # response is returned.
    assert 'path="/health/live"' in response.text
