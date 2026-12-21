"""AG-T006: OIDC bearer-token verification (positive and negative)."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.security.oidc import TokenValidationError, verify_token


def test_valid_token_is_verified_and_claims_are_returned(issue_token: Callable[..., str]) -> None:
    token = issue_token(subject="user-1", roles=["admin"])

    claims = verify_token(token)

    assert claims["sub"] == "user-1"
    assert claims["realm_access"]["roles"] == ["admin"]


def test_expired_token_is_rejected(issue_token: Callable[..., str]) -> None:
    token = issue_token(expires_in=-60)

    with pytest.raises(TokenValidationError, match="expired"):
        verify_token(token)


def test_wrong_issuer_is_rejected(issue_token: Callable[..., str]) -> None:
    token = issue_token(issuer="http://not-our-keycloak:8080/realms/other")

    with pytest.raises(TokenValidationError, match="issuer"):
        verify_token(token)


def test_wrong_audience_is_rejected(issue_token: Callable[..., str]) -> None:
    token = issue_token(audience="some-other-api")

    with pytest.raises(TokenValidationError, match="audience"):
        verify_token(token)


def test_token_signed_by_an_untrusted_key_is_rejected(issue_token: Callable[..., str]) -> None:
    forged_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    token = issue_token(signing_key=forged_key)

    with pytest.raises(TokenValidationError):
        verify_token(token)


def test_token_missing_a_required_claim_is_rejected(issue_token: Callable[..., str]) -> None:
    token = issue_token(subject=None)

    with pytest.raises(TokenValidationError):
        verify_token(token)


def test_malformed_token_is_rejected(issue_token: Callable[..., str]) -> None:
    # issue_token still needs to run once so the JWKS lookup is monkeypatched,
    # even though the token under test is garbage.
    issue_token()

    with pytest.raises(TokenValidationError):
        verify_token("not-a-jwt-at-all")
