from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_liveness() -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_system_info() -> None:
    response = client.get("/api/v1/system/info")
    assert response.status_code == 200
    body = response.json()
    assert body["project"] == "AgentGuard"
    assert body["high_risk_actions_enabled"] is False
    assert body["hidden_chain_of_thought_collection"] is False
