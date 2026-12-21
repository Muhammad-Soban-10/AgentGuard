from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_gateway_health() -> None:
    assert client.get("/health/live").status_code == 200


def test_gateway_ready_reports_config_driven_flags() -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["high_risk_actions_enabled"] is False


def test_starter_inspection_is_observe_only() -> None:
    response = client.post(
        "/inspect",
        json={
            "organization_id": "org-test",
            "correlation_id": "corr-test",
            "event_type": "prompt",
            "payload": {"text": "hello"},
        },
    )
    assert response.status_code == 200
    assert response.json()["decision"] == "OBSERVE_ONLY"
