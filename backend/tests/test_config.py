"""AG-T004: startup tests for valid and invalid backend configurations.

`Settings` must fail fast (raise `pydantic.ValidationError`) for any configuration
that is structurally wrong or unsafe, rather than letting the process start in a
broken or insecure state.
"""

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def _build(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "app_env": "development",
        "database_url": "postgresql+psycopg://agentguard:agentguard@postgres:5432/agentguard",
        "redis_url": "redis://redis:6379/0",
        "object_store_endpoint": "http://minio:9000",
        "object_store_access_key": "change-me",
        "object_store_secret_key": "change-me-now",
        "oidc_issuer_url": "http://keycloak:8080/realms/agentguard-dev",
    }
    base.update(overrides)
    # model_validate (rather than the constructor) so a dynamically-typed override
    # dict is accepted without fighting mypy over the constructor's literal types;
    # invalid values are still caught by the same field/model validators at runtime.
    return Settings.model_validate(base)


def test_default_development_settings_are_valid() -> None:
    settings = _build()
    assert settings.app_env == "development"
    assert settings.fail_closed_high_risk is True


def test_production_settings_with_real_secrets_are_valid() -> None:
    settings = _build(
        app_env="production",
        object_store_access_key="AKIA-real-key",
        object_store_secret_key="a-real-secret-value",
        sdk_registration_secret="a-real-sdk-secret-value",
    )
    assert settings.app_env == "production"


@pytest.mark.parametrize("bad_env", ["prod", "dev", "PRODUCTION", ""])
def test_invalid_app_env_is_rejected(bad_env: str) -> None:
    with pytest.raises(ValidationError):
        _build(app_env=bad_env)


@pytest.mark.parametrize("bad_level", ["debug", "TRACE", "verbose", ""])
def test_invalid_log_level_is_rejected(bad_level: str) -> None:
    with pytest.raises(ValidationError):
        _build(log_level=bad_level)


@pytest.mark.parametrize(
    "bad_url",
    [
        "postgresql://agentguard:agentguard@postgres:5432/agentguard",  # wrong driver
        "mysql+pymysql://user:pass@host/db",
        "not-a-url-at-all",
        "",
    ],
)
def test_invalid_database_url_is_rejected(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        _build(database_url=bad_url)


@pytest.mark.parametrize("bad_url", ["http://redis:6379/0", "not-a-url", ""])
def test_invalid_redis_url_is_rejected(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        _build(redis_url=bad_url)


@pytest.mark.parametrize("bad_url", ["ftp://minio:9000", "minio:9000", ""])
def test_invalid_object_store_endpoint_is_rejected(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        _build(object_store_endpoint=bad_url)


def test_invalid_api_v1_prefix_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _build(api_v1_prefix="api/v1")


@pytest.mark.parametrize("bad_value", [0, -1, -90])
def test_non_positive_retention_settings_are_rejected(bad_value: int) -> None:
    with pytest.raises(ValidationError):
        _build(evidence_retention_days=bad_value)
    with pytest.raises(ValidationError):
        _build(export_retention_hours=bad_value)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_placeholder_object_store_secrets_are_rejected_outside_development(env: str) -> None:
    with pytest.raises(ValidationError):
        _build(app_env=env)


def test_placeholder_secrets_are_allowed_in_development() -> None:
    # Local development must keep working out of the box against .env.example.
    settings = _build(app_env="development")
    assert settings.object_store_access_key == "change-me"
    assert settings.sdk_registration_secret == "change-me-sdk"


@pytest.mark.parametrize("env", ["staging", "production"])
def test_placeholder_sdk_registration_secret_is_rejected_outside_development(env: str) -> None:
    with pytest.raises(ValidationError):
        _build(
            app_env=env,
            object_store_access_key="AKIA-real-key",
            object_store_secret_key="a-real-secret-value",
            # sdk_registration_secret left at its insecure default.
        )


def test_high_risk_actions_require_fail_closed() -> None:
    with pytest.raises(ValidationError):
        _build(high_risk_actions_enabled=True, fail_closed_high_risk=False)


def test_high_risk_actions_allowed_when_fail_closed() -> None:
    settings = _build(high_risk_actions_enabled=True, fail_closed_high_risk=True)
    assert settings.high_risk_actions_enabled is True
