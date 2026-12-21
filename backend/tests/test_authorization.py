"""AG-T007: the `require_permission` dependency itself (positive and negative),
independent of any specific route."""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException

from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.security.principal import AuthenticatedPrincipal
from app.security.roles import ProjectRole

ORG_ID = uuid.uuid4()


def _principal(*roles: ProjectRole) -> AuthenticatedPrincipal:
    return AuthenticatedPrincipal(
        subject="user-1",
        email=None,
        organization_id=ORG_ID,
        roles=frozenset(roles),
        raw_claims={},
    )


def test_allows_a_principal_with_the_required_permission() -> None:
    check = require_permission(Permission.APPROVAL)
    principal = _principal(ProjectRole.APPROVER)

    result = check(principal)

    assert result is principal


def test_denies_a_principal_without_the_required_permission() -> None:
    check = require_permission(Permission.CONNECTOR_ADMIN)
    principal = _principal(ProjectRole.APPROVER)

    with pytest.raises(HTTPException) as excinfo:
        check(principal)

    assert excinfo.value.status_code == 403
    assert "connector_admin" in excinfo.value.detail


def test_denies_a_principal_with_no_roles_at_all() -> None:
    check = require_permission(Permission.READ)
    principal = _principal()

    with pytest.raises(HTTPException) as excinfo:
        check(principal)

    assert excinfo.value.status_code == 403


def test_admin_passes_every_permission_check_except_the_elevated_one() -> None:
    principal = _principal(ProjectRole.ADMIN)
    for permission in Permission:
        if permission is Permission.ORGANIZATION_ADMIN:
            # Spec §8.1: cross-organization work needs an explicit elevated
            # role, which Project Admin is deliberately not.
            continue
        assert require_permission(permission)(principal) is principal


def test_organization_admin_passes_every_permission_check() -> None:
    principal = _principal(ProjectRole.ORGANIZATION_ADMIN)
    for permission in Permission:
        assert require_permission(permission)(principal) is principal
