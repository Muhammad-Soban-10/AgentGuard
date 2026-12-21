"""Authenticated principal (AG-T006): the result of verifying a bearer token
and mapping its roles, ready for AG-T007's authorization checks to consume."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.security.roles import ProjectRole, map_realm_roles_to_project_roles


class PrincipalResolutionError(ValueError):
    """Raised when a token passed signature/issuer/audience/expiry checks but
    lacks a claim AgentGuard requires (e.g. no organization_id claim)."""


@dataclass(frozen=True, slots=True)
class AuthenticatedPrincipal:
    subject: str
    email: str | None
    organization_id: uuid.UUID
    roles: frozenset[ProjectRole]
    raw_claims: dict[str, object]

    def has_role(self, role: ProjectRole) -> bool:
        return role in self.roles


def build_principal(claims: dict[str, object]) -> AuthenticatedPrincipal:
    """Build an `AuthenticatedPrincipal` from already-verified token claims.

    Raises `PrincipalResolutionError` if a claim AgentGuard requires beyond
    baseline OIDC validity (organization_id) is missing or malformed.
    """
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise PrincipalResolutionError("token is missing a subject (sub) claim")

    organization_id_raw = claims.get("organization_id")
    if not isinstance(organization_id_raw, str) or not organization_id_raw:
        raise PrincipalResolutionError("token is missing an organization_id claim")
    try:
        organization_id = uuid.UUID(organization_id_raw)
    except ValueError as exc:
        raise PrincipalResolutionError(
            f"organization_id claim is not a valid UUID: {organization_id_raw!r}"
        ) from exc

    realm_roles: list[str] = []
    realm_access = claims.get("realm_access")
    if isinstance(realm_access, dict):
        roles_value = realm_access.get("roles")
        if isinstance(roles_value, list):
            realm_roles = [role for role in roles_value if isinstance(role, str)]

    email = claims.get("email")

    return AuthenticatedPrincipal(
        subject=subject,
        email=email if isinstance(email, str) else None,
        organization_id=organization_id,
        roles=map_realm_roles_to_project_roles(realm_roles),
        raw_claims=claims,
    )
