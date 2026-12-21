"""Typed, validated worker settings (AG-T004).

Kept separate from `worker.py` so the validation logic is unit-testable on its own,
and mirrors the validation approach used in `backend/app/core/config.py` and
`gateway/app/core/config.py`.
"""

from __future__ import annotations

from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["development", "test", "staging", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    app_env: AppEnv = "development"
    app_version: str = "1.0.0"
    log_level: LogLevel = "INFO"
    redis_url: str = "redis://redis:6379/0"

    # Spec Appendix A.1's minimum environment variables. `worker_concurrency`
    # is bounded rather than free: an unbounded value would let a
    # misconfiguration exhaust the database connection pool the workers share.
    worker_concurrency: int = Field(default=4, gt=0, le=64)
    otel_exporter_otlp_endpoint: str = ""

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False, extra="ignore")

    @field_validator("otel_exporter_otlp_endpoint")
    @classmethod
    def _otlp_endpoint_must_be_http_when_set(cls, value: str) -> str:
        if not value:
            return value
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"}:
            raise ValueError(
                "otel_exporter_otlp_endpoint must be an http(s) URL when set "
                f"(got scheme '{parsed.scheme}')"
            )
        if not parsed.hostname:
            raise ValueError("otel_exporter_otlp_endpoint must include a hostname when set")
        return value

    @field_validator("redis_url")
    @classmethod
    def _redis_url_must_be_well_formed(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme not in {"redis", "rediss"}:
            raise ValueError(
                f"redis_url must use 'redis://' or 'rediss://' (got '{parsed.scheme}')"
            )
        if not parsed.hostname:
            raise ValueError("redis_url must include a hostname")
        return value


settings = Settings()
