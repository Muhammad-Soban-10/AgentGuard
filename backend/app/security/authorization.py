"""Central permission-check enforcement point for API routes (AG-T007).

`require_permission` is the one place a router declares "this endpoint needs
permission X". Per ADR-0001, `app/api/v1/<resource>.py` routers stay thin and
`app/security/` is what enforces authorization decisions — routers must not
hand-roll their own role/permission checks against `AuthenticatedPrincipal`.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import HTTPException, status

from app.api.deps import CurrentPrincipalDep
from app.security.permissions import Permission, principal_has_permission
from app.security.principal import AuthenticatedPrincipal


class PermissionDenied(HTTPException):
    def __init__(self, permission: Permission) -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"principal lacks required permission: {permission.value}",
        )


def require_permission(permission: Permission) -> Callable[..., AuthenticatedPrincipal]:
    """Build a FastAPI dependency that authenticates the caller (via
    `get_current_principal`) and then denies the request with 403 unless the
    principal's roles grant `permission`. Returns the principal on success,
    so a route can still use it (e.g. for its organization_id) via the same
    dependency instead of adding a second one."""

    def _check(principal: CurrentPrincipalDep) -> AuthenticatedPrincipal:
        if not principal_has_permission(principal.roles, permission):
            raise PermissionDenied(permission)
        return principal

    return _check
