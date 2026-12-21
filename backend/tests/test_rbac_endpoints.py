"""AG-T007 evidence, at full request level: hits each /rbac-demo/* endpoint
(one per permission category) with a real bearer token for each project
role, asserting the exact allow/deny matrix end-to-end through FastAPI's
dependency injection — not just the underlying permission table.

Parametrized over `list(Permission)` and `list(ProjectRole)` on purpose:
adding a permission or a role without deciding its place in this matrix is
a test failure, not a silent gap."""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security.permissions import Permission
from app.security.roles import ProjectRole

client = TestClient(app)

_ENDPOINTS: dict[Permission, tuple[str, str]] = {
    Permission.READ: ("get", "/api/v1/rbac-demo/read"),
    Permission.POLICY_EDIT: ("post", "/api/v1/rbac-demo/policy-edit"),
    Permission.APPROVAL: ("post", "/api/v1/rbac-demo/approval"),
    Permission.CONNECTOR_ADMIN: ("post", "/api/v1/rbac-demo/connector-admin"),
    Permission.ACTION_EXECUTION: ("post", "/api/v1/rbac-demo/action-execution"),
    Permission.AUDIT_READ: ("get", "/api/v1/rbac-demo/audit-read"),
    Permission.ORGANIZATION_ADMIN: ("post", "/api/v1/rbac-demo/organization-admin"),
}

_ADMIN_PERMISSIONS = frozenset(
    {
        Permission.READ,
        Permission.POLICY_EDIT,
        Permission.APPROVAL,
        Permission.CONNECTOR_ADMIN,
        Permission.ACTION_EXECUTION,
        Permission.AUDIT_READ,
    }
)

# The same matrix as test_permissions.py's EXPECTED_MATRIX, expressed as the
# expected HTTP outcome for each (role, endpoint) pair.
EXPECTED_ALLOWED: dict[str, frozenset[Permission]] = {
    ProjectRole.VIEWER: frozenset({Permission.READ}),
    ProjectRole.ANALYST: frozenset({Permission.READ}),
    ProjectRole.APPROVER: frozenset({Permission.READ, Permission.APPROVAL}),
    # Auditor/Reviewer (spec §8.2): the only non-admin role that can read the
    # audit trail, and it can do nothing else.
    ProjectRole.AUDITOR: frozenset({Permission.READ, Permission.AUDIT_READ}),
    # Project Admin deliberately does NOT hold ORGANIZATION_ADMIN: §8.1
    # requires cross-organization operations to need "an explicit elevated
    # role", which would mean nothing if the ordinary admin already had it.
    ProjectRole.ADMIN: _ADMIN_PERMISSIONS,
    ProjectRole.ORGANIZATION_ADMIN: _ADMIN_PERMISSIONS | {Permission.ORGANIZATION_ADMIN},
}


def _call(permission: Permission, token: str) -> httpx.Response:
    method, path = _ENDPOINTS[permission]
    return getattr(client, method)(path, headers={"Authorization": f"Bearer {token}"})


@pytest.mark.parametrize("role", list(ProjectRole))
@pytest.mark.parametrize("permission", list(Permission))
def test_rbac_endpoint_matrix(
    role: ProjectRole, permission: Permission, issue_token: Callable[..., str]
) -> None:
    token = issue_token(subject=f"demo-{role.value}", roles=[role.value])

    response = _call(permission, token)

    if permission in EXPECTED_ALLOWED[role]:
        assert response.status_code == 200, (role, permission, response.text)
        assert response.json() == {"permission": permission.value, "result": "allowed"}
    else:
        assert response.status_code == 403, (role, permission, response.text)


def test_rbac_endpoint_without_a_token_is_401_not_403() -> None:
    # Authentication failure and authorization denial must stay distinguishable.
    response = client.get("/api/v1/rbac-demo/read")
    assert response.status_code == 401


def test_admin_with_multiple_roles_still_gets_full_access(issue_token: Callable[..., str]) -> None:
    token = issue_token(subject="demo-multi", roles=["viewer", "admin"])
    for permission in _ADMIN_PERMISSIONS:
        response = _call(permission, token)
        assert response.status_code == 200
    # Holding extra roles never smuggles in the elevated cross-organization
    # permission - a union of two non-elevated roles is still not elevated.
    assert _call(Permission.ORGANIZATION_ADMIN, token).status_code == 403


def test_auditor_can_read_the_audit_trail_but_cannot_change_anything(
    issue_token: Callable[..., str],
) -> None:
    """Separation of duties, end to end: the role that reviews what admins
    did must not itself be able to do any of it."""
    token = issue_token(subject="demo-auditor", roles=["auditor"])

    assert _call(Permission.AUDIT_READ, token).status_code == 200
    assert _call(Permission.READ, token).status_code == 200
    for permission in (
        Permission.POLICY_EDIT,
        Permission.APPROVAL,
        Permission.CONNECTOR_ADMIN,
        Permission.ACTION_EXECUTION,
        Permission.ORGANIZATION_ADMIN,
    ):
        assert _call(permission, token).status_code == 403, permission


def test_admin_cannot_read_audit_trail_without_the_audit_permission_being_granted(
    issue_token: Callable[..., str],
) -> None:
    """The converse guard: `AUDIT_READ` is a real, separately-checked
    permission, not an alias for `READ`. A viewer holds `READ` and must
    still be refused the audit trail."""
    token = issue_token(subject="demo-viewer", roles=["viewer"])
    assert _call(Permission.READ, token).status_code == 200
    assert _call(Permission.AUDIT_READ, token).status_code == 403
