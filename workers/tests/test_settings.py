"""AG-T004: startup tests for valid and invalid worker configurations."""

import pytest
from pydantic import ValidationError
from settings import Settings


def test_default_settings_are_valid() -> None:
    settings = Settings.model_validate({})
    assert settings.redis_url == "redis://redis:6379/0"


@pytest.mark.parametrize("bad_env", ["prod", "DEVELOPMENT", ""])
def test_invalid_app_env_is_rejected(bad_env: str) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"app_env": bad_env})


@pytest.mark.parametrize("bad_level", ["debug", "TRACE", ""])
def test_invalid_log_level_is_rejected(bad_level: str) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"log_level": bad_level})


@pytest.mark.parametrize("bad_url", ["http://redis:6379/0", "not-a-url", ""])
def test_invalid_redis_url_is_rejected(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"redis_url": bad_url})
