"""OIDC bearer-token verification (AG-T006).

Verifies a bearer token's RS256 signature (via the issuer's published JWKS),
issuer, audience, and expiry. This module makes no role or permission
decisions — it only answers "is this token genuinely from our OIDC issuer and
still valid"; role mapping lives in `roles.py`, and AG-T007 builds the
authorization layer that consumes `AuthenticatedPrincipal` (`principal.py`).

No custom password logic exists anywhere in this module or the ones around
it, per the spec's "integrate OIDC ... without custom password logic"
requirement — Keycloak (or any other OIDC-compliant issuer) owns credentials
entirely; AgentGuard only ever sees and verifies the tokens it issues.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
import jwt
from jwt import PyJWKClient

from app.core.config import settings

_DISCOVERY_TTL_SECONDS = 3600
_REQUIRED_CLAIMS = ["exp", "iat", "sub"]


class TokenValidationError(ValueError):
    """Raised for any bearer token that fails signing-key resolution,
    signature, issuer, audience, or expiry checks."""


class _SigningKeyResolver(Protocol):
    def get_signing_key_from_jwt(self, token: str) -> Any: ...


@dataclass
class _DiscoveryCacheEntry:
    jwks_uri: str
    fetched_at: float


_discovery_cache: dict[str, _DiscoveryCacheEntry] = {}
_jwk_clients: dict[str, PyJWKClient] = {}


def _discover_jwks_uri(issuer_url: str) -> str:
    cached = _discovery_cache.get(issuer_url)
    if cached is not None and (time.monotonic() - cached.fetched_at) < _DISCOVERY_TTL_SECONDS:
        return cached.jwks_uri

    discovery_url = issuer_url.rstrip("/") + "/.well-known/openid-configuration"
    response = httpx.get(discovery_url, timeout=5.0)
    response.raise_for_status()
    jwks_uri = response.json()["jwks_uri"]
    _discovery_cache[issuer_url] = _DiscoveryCacheEntry(
        jwks_uri=jwks_uri, fetched_at=time.monotonic()
    )
    return jwks_uri


def _get_jwk_client(issuer_url: str) -> _SigningKeyResolver:
    """Resolve (and cache) the `PyJWKClient` for this issuer.

    Split out as its own function purely so tests can monkeypatch it and
    supply a fake signing key, instead of needing a real Keycloak/JWKS
    endpoint reachable over the network.
    """
    jwks_uri = _discover_jwks_uri(issuer_url)
    client = _jwk_clients.get(jwks_uri)
    if client is None:
        client = PyJWKClient(jwks_uri, cache_keys=True)
        _jwk_clients[jwks_uri] = client
    return client


def verify_token(token: str) -> dict[str, Any]:
    """Verify a bearer token's signature, issuer, audience, and expiry.

    Returns the decoded claims on success. Raises `TokenValidationError` on
    any failure — an unresolvable signing key, bad signature, wrong issuer,
    wrong audience, expiry, or a missing required claim.
    """
    try:
        jwk_client = _get_jwk_client(settings.oidc_issuer_url)
        signing_key = jwk_client.get_signing_key_from_jwt(token)
    except (jwt.PyJWKClientError, httpx.HTTPError) as exc:
        raise TokenValidationError(
            f"could not resolve a signing key for this token: {exc}"
        ) from exc

    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=settings.oidc_issuer_url,
            audience=settings.oidc_api_audience,
            options={"require": _REQUIRED_CLAIMS},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenValidationError("token has expired") from exc
    except jwt.InvalidAudienceError as exc:
        raise TokenValidationError("token audience does not match this API") from exc
    except jwt.InvalidIssuerError as exc:
        raise TokenValidationError(
            "token issuer does not match the configured OIDC issuer"
        ) from exc
    except jwt.PyJWTError as exc:
        raise TokenValidationError(f"token failed validation: {exc}") from exc

    return claims
