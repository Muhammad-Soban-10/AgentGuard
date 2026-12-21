"""AG-T006: building an AuthenticatedPrincipal from verified token claims."""

from __future__ import annotations

import uuid

import pytest

from app.security.principal import PrincipalResolutionError, build_principal
from app.security.roles import ProjectRole

ORG_ID = "11111111-1111-4111-8111-111111111111"


def _claims(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "sub": "user-1",
        "email": "user-1@example.test",
        "organization_id": ORG_ID,
        "realm_access": {"roles": ["admin"]},
    }
    base.update(overrides)
    return base


def test_valid_claims_produce_a_principal_with_mapped_roles() -> None:
    principal = build_principal(_claims())

    assert principal.subject == "user-1"
    assert principal.email == "user-1@example.test"
    assert principal.organization_id == uuid.UUID(ORG_ID)
    assert principal.roles == {ProjectRole.ADMIN}
    assert principal.has_role(ProjectRole.ADMIN)
    assert not principal.has_role(ProjectRole.VIEWER)


def test_missing_subject_is_rejected() -> None:
    claims = _claims()
    del claims["sub"]
    with pytest.raises(PrincipalResolutionError, match="subject"):
        build_principal(claims)


def test_missing_organization_id_is_rejected() -> None:
    claims = _claims()
    del claims["organization_id"]
    with pytest.raises(PrincipalResolutionError, match="organization_id"):
        build_principal(claims)


def test_malformed_organization_id_is_rejected() -> None:
    with pytest.raises(PrincipalResolutionError, match="organization_id"):
        build_principal(_claims(organization_id="not-a-uuid"))


def test_missing_realm_access_yields_no_roles_rather_than_raising() -> None:
    claims = _claims()
    del claims["realm_access"]
    principal = build_principal(claims)
    assert principal.roles == frozenset()


def test_missing_email_yields_none() -> None:
    claims = _claims()
    del claims["email"]
    principal = build_principal(claims)
    assert principal.email is None
