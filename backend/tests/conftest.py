"""Shared fixtures for backend tests."""

from __future__ import annotations

import shutil
import socket
import subprocess
import time
from collections.abc import Callable, Generator
from typing import Any

import boto3
import jwt as _jwt
import pytest
import redis as redis_lib
from botocore.client import BaseClient
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, RSAPublicKey
from moto import mock_aws
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.security.oidc as oidc_module
from app.core import models as _models  # noqa: F401  (registers models on Base.metadata)
from app.core.config import settings
from app.core.db import Base
from app.domain.agent_sessions import models as _agent_sessions_models  # noqa: F401
from app.domain.approval import models as _approval_models  # noqa: F401
from app.domain.audit import models as _audit_models  # noqa: F401
from app.domain.gateway_events import models as _gateway_event_models  # noqa: F401
from app.domain.investigation import models as _investigation_models  # noqa: F401
from app.domain.mcp_trust import models as _mcp_trust_models  # noqa: F401
from app.domain.memory_security import models as _memory_security_models  # noqa: F401
from app.domain.notifications import models as _notifications_models  # noqa: F401
from app.domain.output_validation import models as _output_validation_models  # noqa: F401
from app.domain.policy_admin import models as _policy_admin_models  # noqa: F401
from app.domain.rag_ingestion import models as _rag_ingestion_models  # noqa: F401
from app.domain.registry import models as _registry_models  # noqa: F401
from app.domain.tool_authorization import models as _tool_authorization_models  # noqa: F401

# Matches deployments/keycloak/agentguard-dev-realm.json's demo users.
DEMO_ORGANIZATION_ID = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def sqlite_session() -> Generator[Session, None, None]:
    """An isolated in-memory SQLite session with all ORM tables created.

    These are unit tests of the ORM models and `OrganizationScope` construction
    logic, not of Postgres itself: AG-T008 adds the Alembic baseline against
    this same portable-type approach. Using SQLite here keeps this test suite
    fast and dependency-free; the real target in dev/prod is unchanged
    (Postgres via DATABASE_URL).

    `StaticPool` + `check_same_thread=False`: an HTTP-level test (AG-T012+)
    drives this session through a real `TestClient` request, and FastAPI
    runs sync endpoint functions in a worker thread
    (`starlette.concurrency.run_in_threadpool`) - a different thread than
    the one that created this engine. Plain SQLite's default pooling ties
    an in-memory database to the connection that created it, so a different
    thread would see a distinct, empty database ("no such table...");
    `StaticPool` shares the one connection across threads instead, which is
    safe here because each test gets its own fixture-scoped engine/session
    (never shared across tests or truly concurrent requests).
    """
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = Session(bind=engine, future=True)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="session")
def redis_test_url() -> Generator[str, None, None]:
    """Starts a real, throwaway `redis-server` process (AG-T009) for genuine
    end-to-end isolation testing of organization-scoped cache/queue keys -
    not a mock of the Redis protocol. Session-scoped so the process starts
    once; `redis_client` below flushes it before each test for isolation
    between tests. Skips (rather than failing) if `redis-server` isn't on
    PATH, since it's a real external binary, not a Python dependency."""
    if shutil.which("redis-server") is None:
        pytest.skip("redis-server binary is not available in this environment")

    port = _free_tcp_port()
    process = subprocess.Popen(
        ["redis-server", "--port", str(port), "--save", "", "--appendonly", "no"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"redis://127.0.0.1:{port}/0"
    try:
        client = redis_lib.Redis.from_url(url)
        deadline = time.monotonic() + 5.0
        ready = False
        while time.monotonic() < deadline:
            try:
                ready = bool(client.ping())
                break
            except redis_lib.exceptions.ConnectionError:
                time.sleep(0.05)
        client.close()
        if not ready:
            raise RuntimeError("redis-server did not become ready in time")
        yield url
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


@pytest.fixture
def redis_client(redis_test_url: str) -> Generator[redis_lib.Redis, None, None]:
    client = redis_lib.Redis.from_url(redis_test_url, decode_responses=True)
    client.flushdb()
    try:
        yield client
    finally:
        client.flushdb()
        client.close()


@pytest.fixture
def s3_client() -> Generator[BaseClient, None, None]:
    """A real boto3 S3 client against `moto`'s in-process mock AWS server
    (AG-T009) - exercises the actual S3 API surface (bucket operations,
    pagination, error codes), not a hand-rolled stand-in for it. The real
    target in dev/prod is unchanged (MinIO locally, S3-compatible storage in
    production, per ADR-0004)."""
    with mock_aws():
        client = boto3.client(
            "s3",
            region_name="us-east-1",
            aws_access_key_id="test",
            aws_secret_access_key="test",
        )
        yield client


@pytest.fixture
def s3_bucket(s3_client: BaseClient) -> str:
    bucket = "agentguard-test-bucket"
    s3_client.create_bucket(Bucket=bucket)
    return bucket


@pytest.fixture(scope="session")
def rsa_keypair() -> tuple[RSAPrivateKey, RSAPublicKey]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private_key, private_key.public_key()


@pytest.fixture
def issue_token(
    rsa_keypair: tuple[RSAPrivateKey, RSAPublicKey],
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., str]:
    """Signs a test JWT and points `app.security.oidc` at its matching public
    key, so `verify_token()` exercises real RS256 signature/issuer/audience/
    expiry validation without any network call to a real Keycloak/JWKS
    endpoint. Every keyword defaults to a *valid* token against the real
    `settings.oidc_*` values; individual tests override one field at a time
    to produce a specific invalid case.
    """
    private_key, public_key = rsa_keypair

    class _FakeSigningKey:
        def __init__(self, key: Any) -> None:
            self.key = key

    class _FakeJWKClient:
        def get_signing_key_from_jwt(self, token: str) -> _FakeSigningKey:
            return _FakeSigningKey(public_key)

    monkeypatch.setattr(oidc_module, "_get_jwk_client", lambda issuer_url: _FakeJWKClient())

    def _issue(
        *,
        subject: str | None = "test-user",
        organization_id: str | None = DEMO_ORGANIZATION_ID,
        roles: list[str] | None = None,
        issuer: str | None = None,
        audience: str | None = None,
        expires_in: int = 300,
        email: str | None = "test-user@example.test",
        signing_key: RSAPrivateKey | None = None,
        extra_claims: dict[str, Any] | None = None,
    ) -> str:
        now = int(time.time())
        payload: dict[str, Any] = {
            "iss": issuer if issuer is not None else settings.oidc_issuer_url,
            "aud": audience if audience is not None else settings.oidc_api_audience,
            "iat": now,
            "exp": now + expires_in,
        }
        if subject is not None:
            payload["sub"] = subject
        if organization_id is not None:
            payload["organization_id"] = organization_id
        if email is not None:
            payload["email"] = email
        if roles is not None:
            payload["realm_access"] = {"roles": roles}
        if extra_claims:
            payload.update(extra_claims)
        return _jwt.encode(
            payload,
            signing_key if signing_key is not None else private_key,
            algorithm="RS256",
            headers={"kid": "test-kid"},
        )

    return _issue
