"""Fixtures for the golden E2E workflow suite (AG-T085).

`tests/e2e/` sits outside `backend/`'s own test tree, so `backend/tests/
conftest.py`'s fixtures are not automatically in scope here (pytest only
auto-discovers a `conftest.py` from a test file's own directory upward,
and `backend/tests/` intentionally has no `__init__.py` per that
directory's own `backend/conftest.py`, so it cannot be imported as a
package either). This file duplicates only the two fixtures these golden
workflows actually need (`sqlite_session`, `issue_token`) rather than
restructuring the test tree to share them - the same "each module's test
boilerplate is expected to be independently readable, duplication is an
accepted, documented cost" judgment call ADR-0001 already made for
`policy_admin_service._resolve_fixtures_root` (duplicating `investigation_
service`'s) and `token_validation.is_token_usable` (duplicating
`agent_sessions.revocation`'s shape).
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import jwt as _jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, RSAPublicKey
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND_ROOT))

import app.security.oidc as oidc_module  # noqa: E402
from app.core import models as _models  # noqa: E402,F401 (registers models on Base.metadata)
from app.core.config import settings  # noqa: E402
from app.core.db import Base  # noqa: E402
from app.domain.agent_sessions import models as _agent_sessions_models  # noqa: E402,F401
from app.domain.approval import models as _approval_models  # noqa: E402,F401
from app.domain.gateway_events import models as _gateway_event_models  # noqa: E402,F401
from app.domain.investigation import models as _investigation_models  # noqa: E402,F401
from app.domain.mcp_trust import models as _mcp_trust_models  # noqa: E402,F401
from app.domain.memory_security import models as _memory_security_models  # noqa: E402,F401
from app.domain.notifications import models as _notifications_models  # noqa: E402,F401
from app.domain.output_validation import models as _output_validation_models  # noqa: E402,F401
from app.domain.policy_admin import models as _policy_admin_models  # noqa: E402,F401
from app.domain.rag_ingestion import models as _rag_ingestion_models  # noqa: E402,F401
from app.domain.registry import models as _registry_models  # noqa: E402,F401
from app.domain.tool_authorization import models as _tool_authorization_models  # noqa: E402,F401

DEMO_ORGANIZATION_ID = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def sqlite_session() -> Generator[Session, None, None]:
    """See `backend/tests/conftest.py`'s own fixture of the same name for
    the full rationale (StaticPool for cross-thread TestClient requests,
    SQLite portability). Kept in sync with it by hand, deliberately."""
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


@pytest.fixture(scope="session")
def rsa_keypair() -> tuple[RSAPrivateKey, RSAPublicKey]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private_key, private_key.public_key()


@pytest.fixture
def issue_token(
    rsa_keypair: tuple[RSAPrivateKey, RSAPublicKey],
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., str]:
    """See `backend/tests/conftest.py`'s own fixture of the same name -
    signs a real RS256 JWT and points `app.security.oidc` at its matching
    public key so `verify_token()` runs its real signature/issuer/
    audience/expiry logic without a network call."""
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
