"""Typed, validated application settings (AG-T004).

Settings are loaded once from the environment (or `.env`) and validated eagerly at
import time via `settings = Settings()` below. An invalid or unsafe configuration
must raise `pydantic.ValidationError` and prevent the process from starting rather
than allowing the service to come up in a silently broken or insecure state.
"""

from __future__ import annotations

import json
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["development", "test", "staging", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

# Placeholder credentials shipped in .env.example. These must never be treated as
# real secrets outside of local development.
_INSECURE_DEFAULT_SECRETS = {"change-me", "change-me-now", "change-me-sdk"}


class Settings(BaseSettings):
    app_env: AppEnv = "development"
    app_name: str = "AgentGuard"
    app_version: str = "1.0.0"
    api_v1_prefix: str = "/api/v1"
    log_level: LogLevel = "INFO"

    database_url: str = "postgresql+psycopg://agentguard:agentguard@postgres:5432/agentguard"
    redis_url: str = "redis://redis:6379/0"

    object_store_endpoint: str = "http://minio:9000"
    object_store_access_key: str = "change-me"
    object_store_secret_key: str = "change-me-now"
    object_store_bucket: str = "agentguard-evidence"

    oidc_issuer_url: str = "http://keycloak:8080/realms/agentguard-dev"
    oidc_client_id: str = "agentguard-ui"
    oidc_api_audience: str = "agentguard-api"

    # Shared secret backing the SDK registration endpoint's HMAC signature
    # path (AG-T021) - a coarser-grained, lower-trust credential than an
    # OIDC client-credentials token: it only ever authorizes creating/
    # updating DRAFT/UNTRUSTED registry rows (never lifecycle/trust state),
    # so a leaked secret's blast radius is bounded by that governance floor.
    # A per-organization secret store would tighten this further; out of
    # scope for AG-T021, which only depends on T012-T019.
    sdk_registration_secret: str = "change-me-sdk"

    support_demo_enabled: bool = False
    model_base_url: str = ""
    model_name: str = "qwen-local"
    model_gateway_token: str = ""
    high_risk_actions_enabled: bool = False
    sandbox_actions_enabled: bool = True
    fail_closed_high_risk: bool = True

    evidence_retention_days: int = Field(default=90, gt=0)
    export_retention_hours: int = Field(default=24, gt=0)

    # Specification Appendix A.1 "minimum environment variables". An empty
    # `otel_exporter_otlp_endpoint` keeps the ConsoleSpanExporter default
    # (the honest local behaviour); setting it switches `configure_tracing`
    # onto a real OTLP collector without any code change.
    otel_exporter_otlp_endpoint: str = ""
    worker_concurrency: int = Field(default=4, gt=0, le=64)

    # Centralized, auditable feature flags (NFR-012). One JSON object so a
    # deployment can toggle risky/optional capabilities without shipping a
    # new Settings field per flag; `feature_flag()` below is the single
    # read path, and `/api/v1/system/info` exposes the resolved set.
    feature_flags_json: str = "{}"

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False, extra="ignore")

    @property
    def feature_flags(self) -> dict[str, Any]:
        """The parsed `FEATURE_FLAGS_JSON` object. Validated at startup by
        `_feature_flags_json_must_be_an_object`, so this never raises."""
        parsed: dict[str, Any] = json.loads(self.feature_flags_json)
        return parsed

    def feature_flag(self, name: str, default: bool = False) -> bool:
        value = self.feature_flags.get(name, default)
        return bool(value)

    @field_validator("api_v1_prefix")
    @classmethod
    def _prefix_must_be_rooted(cls, value: str) -> str:
        if not value.startswith("/"):
            raise ValueError("api_v1_prefix must start with '/'")
        return value

    @field_validator("database_url")
    @classmethod
    def _database_url_must_use_psycopg(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme != "postgresql+psycopg":
            raise ValueError(
                "database_url must use the 'postgresql+psycopg://' scheme "
                f"(got scheme '{parsed.scheme}')"
            )
        if not parsed.hostname:
            raise ValueError("database_url must include a hostname")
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

    @field_validator("feature_flags_json")
    @classmethod
    def _feature_flags_json_must_be_an_object(cls, value: str) -> str:
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"feature_flags_json must be valid JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError(
                "feature_flags_json must be a JSON object mapping flag names to values "
                f"(got {type(parsed).__name__})"
            )
        return value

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

    @field_validator("object_store_endpoint", "oidc_issuer_url")
    @classmethod
    def _url_must_be_http(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"}:
            raise ValueError(f"expected an http(s) URL, got scheme '{parsed.scheme}' for '{value}'")
        if not parsed.hostname:
            raise ValueError(f"expected a URL with a hostname, got '{value}'")
        return value

    @model_validator(mode="after")
    def _reject_placeholder_secrets_outside_development(self) -> Settings:
        if self.app_env in ("staging", "production"):
            if self.object_store_access_key in _INSECURE_DEFAULT_SECRETS:
                raise ValueError(
                    "object_store_access_key is still the insecure template default; "
                    f"a real secret is required outside development (app_env={self.app_env!r})"
                )
            if self.object_store_secret_key in _INSECURE_DEFAULT_SECRETS:
                raise ValueError(
                    "object_store_secret_key is still the insecure template default; "
                    f"a real secret is required outside development (app_env={self.app_env!r})"
                )
            if self.sdk_registration_secret in _INSECURE_DEFAULT_SECRETS:
                raise ValueError(
                    "sdk_registration_secret is still the insecure template default; "
                    f"a real secret is required outside development (app_env={self.app_env!r})"
                )
        return self

    @model_validator(mode="after")
    def _high_risk_actions_require_fail_closed(self) -> Settings:
        if self.high_risk_actions_enabled and not self.fail_closed_high_risk:
            raise ValueError(
                "high_risk_actions_enabled=True requires fail_closed_high_risk=True; "
                "high-risk actions must never run with fail-open behavior"
            )
        return self


settings = Settings()
