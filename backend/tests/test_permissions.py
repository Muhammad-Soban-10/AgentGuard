"""AG-T007 evidence: permission matrix tests, including denials."""

from __future__ import annotations

import itertools

import pytest

from app.security.permissions import (
    Permission,
    permissions_for_role,
    permissions_for_roles,
    principal_has_permission,
    role_has_permission,
)
from app.security.roles import ProjectRole

# The full role x permission matrix, spelled out explicitly (not derived from
# the implementation) so a change to _ROLE_PERMISSIONS is caught here rather
# than silently accepted because the test re-derives the same table.
EXPECTED_MATRIX: dict[ProjectRole, frozenset[Permission]] = {
    ProjectRole.VIEWER: frozenset({Permission.READ}),
    ProjectRole.ANALYST: frozenset({Permission.READ}),
    ProjectRole.APPROVER: frozenset({Permission.READ, Permission.APPROVAL}),
    ProjectRole.AUDITOR: frozenset({Permission.READ, Permission.AUDIT_READ}),
    ProjectRole.ADMIN: frozenset(
        {
            Permission.READ,
            Permission.POLICY_EDIT,
            Permission.APPROVAL,
            Permission.CONNECTOR_ADMIN,
            Permission.ACTION_EXECUTION,
            Permission.AUDIT_READ,
        }
    ),
    ProjectRole.ORGANIZATION_ADMIN: frozenset(
        {
            Permission.READ,
            Permission.POLICY_EDIT,
            Permission.APPROVAL,
            Permission.CONNECTOR_ADMIN,
            Permission.ACTION_EXECUTION,
            Permission.AUDIT_READ,
            Permission.ORGANIZATION_ADMIN,
        }
    ),
}


@pytest.mark.parametrize(
    ("role", "permission"),
    list(itertools.product(ProjectRole, Permission)),
)
def test_permission_matrix_cell(role: ProjectRole, permission: Permission) -> None:
    """Every (role, permission) cell of the full matrix, positive and negative."""
    expected = permission in EXPECTED_MATRIX[role]
    assert role_has_permission(role, permission) is expected


def test_every_role_appears_in_the_matrix() -> None:
    assert set(EXPECTED_MATRIX) == set(ProjectRole)


def test_every_permission_is_held_by_at_least_one_role() -> None:
    """A permission no role can ever hold is dead code that silently locks
    an endpoint out of reach - catch it here rather than in production."""
    granted = frozenset().union(*EXPECTED_MATRIX.values())
    assert granted == frozenset(Permission)


def test_project_admin_has_every_permission_except_the_elevated_one() -> None:
    """Spec §8.1 requires cross-organization operations to go through "an
    explicit elevated role". If the ordinary Project Admin already held
    `ORGANIZATION_ADMIN`, that requirement would be satisfied only on
    paper."""
    assert permissions_for_role(ProjectRole.ADMIN) == frozenset(Permission) - {
        Permission.ORGANIZATION_ADMIN
    }
    assert not role_has_permission(ProjectRole.ADMIN, Permission.ORGANIZATION_ADMIN)


def test_organization_admin_has_every_permission() -> None:
    assert permissions_for_role(ProjectRole.ORGANIZATION_ADMIN) == frozenset(Permission)


def test_auditor_can_read_audit_trail_and_nothing_mutating() -> None:
    assert permissions_for_role(ProjectRole.AUDITOR) == {
        Permission.READ,
        Permission.AUDIT_READ,
    }
    for permission in (
        Permission.POLICY_EDIT,
        Permission.APPROVAL,
        Permission.CONNECTOR_ADMIN,
        Permission.ACTION_EXECUTION,
        Permission.ORGANIZATION_ADMIN,
    ):
        assert not role_has_permission(ProjectRole.AUDITOR, permission), permission


def test_read_permission_does_not_imply_audit_read() -> None:
    """The audit trail records everyone's activity across every module, so
    being able to read a registry must not implicitly grant it."""
    for role in (ProjectRole.VIEWER, ProjectRole.ANALYST, ProjectRole.APPROVER):
        assert role_has_permission(role, Permission.READ)
        assert not role_has_permission(role, Permission.AUDIT_READ)


def test_viewer_has_only_read() -> None:
    assert permissions_for_role(ProjectRole.VIEWER) == {Permission.READ}


def test_analyst_has_only_read() -> None:
    assert permissions_for_role(ProjectRole.ANALYST) == {Permission.READ}


def test_analyst_is_denied_policy_edit_and_approval() -> None:
    # Explicitly called out because the realm role description promises this.
    assert not role_has_permission(ProjectRole.ANALYST, Permission.POLICY_EDIT)
    assert not role_has_permission(ProjectRole.ANALYST, Permission.APPROVAL)


def test_approver_has_read_and_approval_but_nothing_else() -> None:
    assert permissions_for_role(ProjectRole.APPROVER) == {
        Permission.READ,
        Permission.APPROVAL,
    }
    assert not role_has_permission(ProjectRole.APPROVER, Permission.POLICY_EDIT)
    assert not role_has_permission(ProjectRole.APPROVER, Permission.CONNECTOR_ADMIN)
    assert not role_has_permission(ProjectRole.APPROVER, Permission.ACTION_EXECUTION)


def test_permissions_for_roles_is_the_union_across_multiple_roles() -> None:
    combined = permissions_for_roles(frozenset({ProjectRole.VIEWER, ProjectRole.APPROVER}))
    assert combined == {Permission.READ, Permission.APPROVAL}


def test_permissions_for_roles_of_empty_set_is_empty() -> None:
    assert permissions_for_roles(frozenset()) == frozenset()


def test_principal_has_permission_true_and_false_cases() -> None:
    roles = frozenset({ProjectRole.APPROVER})
    assert principal_has_permission(roles, Permission.APPROVAL) is True
    assert principal_has_permission(roles, Permission.CONNECTOR_ADMIN) is False
