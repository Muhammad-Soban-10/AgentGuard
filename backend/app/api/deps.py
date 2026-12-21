"""Shared FastAPI dependencies for the API layer.

AG-T005 introduced organization-context resolution with an interim header
read. AG-T006 replaces that: `get_current_principal` verifies the caller's
OIDC bearer token and maps its realm roles (see `app/security/`), and
`get_organization_context` now derives its `OrganizationContext` from the
authenticated principal's `organization_id` claim rather than a trusted
header. Workspace selection stays header-based (`X-Workspace-Id`) since
workspace is not yet part of the token.

Role-based *authorization* (which roles may do what) is not implemented
here — AG-T007 builds that layer on top of `AuthenticatedPrincipal.roles`.
This module only answers "who is calling, and for which organization".
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.org_scope import OrganizationContext
from app.security.oidc import TokenValidationError, verify_token
from app.security.principal import (
    AuthenticatedPrincipal,
    PrincipalResolutionError,
    build_principal,
)

_bearer_scheme = HTTPBearer(auto_error=False)


def get_current_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)] = None,
) -> AuthenticatedPrincipal:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing bearer token")
    try:
        claims = verify_token(credentials.credentials)
        return build_principal(claims)
    except (TokenValidationError, PrincipalResolutionError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc


CurrentPrincipalDep = Annotated[AuthenticatedPrincipal, Depends(get_current_principal)]


def get_organization_context(
    principal: CurrentPrincipalDep,
    x_workspace_id: Annotated[str | None, Header(alias="X-Workspace-Id")] = None,
) -> OrganizationContext:
    workspace_id: uuid.UUID | None = None
    if x_workspace_id:
        try:
            workspace_id = uuid.UUID(x_workspace_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"X-Workspace-Id is not a valid UUID: {x_workspace_id!r}",
            ) from exc
    return OrganizationContext(organization_id=principal.organization_id, workspace_id=workspace_id)


OrganizationContextDep = Annotated[OrganizationContext, Depends(get_organization_context)]
