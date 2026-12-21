"""Typed, validated gateway settings (AG-T004).

Mirrors `backend/app/core/config.py`'s validation approach. The gateway is a
separate deployable process from the API (ADR-0002), so it keeps its own
`Settings` rather than importing the backend's — but the same rule applies:
an invalid or unsafe configuration must raise `pydantic.ValidationError` at
import time and prevent the process from starting.
"""

from __future__ import annotations

import uuid
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["development", "test", "staging", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

# Placeholder credential shipped in .env.example / the default below. Must
# never be treated as a real secret outside of local development - mirrors
# `backend/app/core/config.py::_INSECURE_DEFAULT_SECRETS`.
_INSECURE_DEFAULT_GATEWAY_CLIENT_SECRET = "change-me-gateway-client-secret"


class GatewayClientCredential(BaseModel):
    """One gateway client's credential and the single organization it may
    submit events for (AG-T024).

    A gateway client authenticates the *AI application/agent process*
    calling the gateway, which is a different identity than the OIDC
    end-user token an admin uses against `api/` (ADR-0002: "authenticated
    via separate gateway-client credentials"). Binding a client to exactly
    one `organization_id` here - rather than trusting whatever
    `organization_id` a request claims - is what stops one tenant's
    compromised or misconfigured client from submitting events into another
    tenant's registry.
    """

    secret: str
    organization_id: uuid.UUID


class Settings(BaseSettings):
    app_env: AppEnv = "development"
    app_version: str = "1.0.0"
    log_level: LogLevel = "INFO"

    # Spec Appendix A.1. Unset keeps the ConsoleSpanExporter default; set,
    # the gateway batches spans to a real collector - which is what makes
    # §9.2's "trace context must propagate from browser/API through domain
    # services ... and outbound connector requests" observable end to end.
    otel_exporter_otlp_endpoint: str = ""

    api_base_url: str = "http://api:8000"
    model_gateway_token: str = ""
    live_model: bool = False
    gateway_port: int = Field(default=8010, gt=0, le=65535)
    gateway_max_body_bytes: int = Field(default=1_048_576, gt=0)
    gateway_stream_buffer_bytes: int = Field(default=262_144, gt=0)

    oidc_issuer_url: str = "http://keycloak:8080/realms/agentguard-dev"
    oidc_client_id: str = "agentguard-ui"
    oidc_api_audience: str = "agentguard-api"

    high_risk_actions_enabled: bool = False
    sandbox_actions_enabled: bool = True
    fail_closed_high_risk: bool = True

    fixture_rag_base_url: str = "http://fixture-server:8081"
    fixture_mcp_base_url: str = "http://fixture-server:8081"

    # client_id -> credential. Overridable via the GATEWAY_CLIENTS env var as
    # a JSON object (pydantic-settings parses complex/model-typed env values
    # as JSON automatically), e.g.
    # GATEWAY_CLIENTS={"acme-agent-1": {"secret": "...", "organization_id": "..."}}
    # The single default entry is a development-only fixture client sharing
    # the same dev organization id used by the frontend's seed fixtures
    # (AG-T022's `SEED_FIXTURES`), so a local end-to-end walkthrough can use
    # one consistent organization across the whole stack.
    gateway_clients: dict[str, GatewayClientCredential] = Field(
        default_factory=lambda: {
            "agentguard-dev-client": GatewayClientCredential(
                secret=_INSECURE_DEFAULT_GATEWAY_CLIENT_SECRET,
                organization_id=uuid.UUID("11111111-1111-4111-8111-111111111111"),
            )
        }
    )

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False, extra="ignore")

    @field_validator(
        "api_base_url",
        "oidc_issuer_url",
        "fixture_rag_base_url",
        "fixture_mcp_base_url",
    )
    @classmethod
    def _url_must_be_http(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"}:
            raise ValueError(f"expected an http(s) URL, got scheme '{parsed.scheme}' for '{value}'")
        if not parsed.hostname:
            raise ValueError(f"expected a URL with a hostname, got '{value}'")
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

    @model_validator(mode="after")
    def _stream_buffer_within_max_body(self) -> Settings:
        if self.gateway_stream_buffer_bytes > self.gateway_max_body_bytes:
            raise ValueError(
                "gateway_stream_buffer_bytes "
                f"({self.gateway_stream_buffer_bytes}) must not exceed "
                f"gateway_max_body_bytes ({self.gateway_max_body_bytes})"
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

    @model_validator(mode="after")
    def _reject_placeholder_gateway_client_secrets_outside_development(self) -> Settings:
        if self.app_env in ("staging", "production"):
            for client_id, credential in self.gateway_clients.items():
                if credential.secret == _INSECURE_DEFAULT_GATEWAY_CLIENT_SECRET:
                    raise ValueError(
                        f"gateway_clients[{client_id!r}].secret is still the insecure "
                        f"template default; a real secret is required outside "
                        f"development (app_env={self.app_env!r})"
                    )
        return self


settings = Settings()
