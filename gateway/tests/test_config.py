"""AG-T004: startup tests for valid and invalid gateway configurations."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def _build(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "app_env": "development",
        "api_base_url": "http://api:8000",
        "oidc_issuer_url": "http://keycloak:8080/realms/agentguard-dev",
        "fixture_rag_base_url": "http://fixture-server:8081",
        "fixture_mcp_base_url": "http://fixture-server:8081",
    }
    base.update(overrides)
    # model_validate (rather than the constructor) so a dynamically-typed override
    # dict is accepted without fighting mypy over the constructor's literal types;
    # invalid values are still caught by the same field/model validators at runtime.
    return Settings.model_validate(base)


def test_default_settings_are_valid() -> None:
    settings = _build()
    assert settings.gateway_port == 8010
    assert settings.fail_closed_high_risk is True


@pytest.mark.parametrize("bad_env", ["prod", "DEVELOPMENT", ""])
def test_invalid_app_env_is_rejected(bad_env: str) -> None:
    with pytest.raises(ValidationError):
        _build(app_env=bad_env)


@pytest.mark.parametrize("bad_url", ["ftp://api:8000", "api:8000", ""])
def test_invalid_api_base_url_is_rejected(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        _build(api_base_url=bad_url)


@pytest.mark.parametrize("bad_port", [0, -1, 70000])
def test_invalid_gateway_port_is_rejected(bad_port: int) -> None:
    with pytest.raises(ValidationError):
        _build(gateway_port=bad_port)


@pytest.mark.parametrize("bad_value", [0, -1])
def test_non_positive_body_and_buffer_limits_are_rejected(bad_value: int) -> None:
    with pytest.raises(ValidationError):
        _build(gateway_max_body_bytes=bad_value)
    with pytest.raises(ValidationError):
        _build(gateway_stream_buffer_bytes=bad_value)


def test_stream_buffer_larger_than_max_body_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _build(gateway_max_body_bytes=1000, gateway_stream_buffer_bytes=2000)


def test_stream_buffer_equal_to_max_body_is_allowed() -> None:
    settings = _build(gateway_max_body_bytes=1000, gateway_stream_buffer_bytes=1000)
    assert settings.gateway_stream_buffer_bytes == 1000


def test_high_risk_actions_require_fail_closed() -> None:
    with pytest.raises(ValidationError):
        _build(high_risk_actions_enabled=True, fail_closed_high_risk=False)


def test_high_risk_actions_allowed_when_fail_closed() -> None:
    settings = _build(high_risk_actions_enabled=True, fail_closed_high_risk=True)
    assert settings.high_risk_actions_enabled is True
