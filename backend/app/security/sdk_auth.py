"""SDK registration authentication (AG-T021): "signed or authenticated".

Two independent ways an AI application/agent can prove it may register
entities into an organization's registry:

- **Authenticated**: a normal OIDC bearer token (human or a Keycloak
  client-credentials machine identity - `verify_token`/`build_principal`
  don't care which) carrying `Permission.CONNECTOR_ADMIN`, exactly like the
  human-admin registry CRUD API (`app.api.v1.registry`).
- **Signed**: no OIDC token at all - the request is HMAC-signed with the
  shared `settings.sdk_registration_secret` instead (`app.security.
  sdk_signing`), for an AI application that only has that shared secret.

Either path resolves to the target `organization_id`; which one applies is
decided by which credentials the request actually carries (an `Authorization`
header takes priority, since a bearer token is the stronger credential), not
by anything the caller can select directly.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, Request, status

from app.core.config import settings
from app.security.oidc import TokenValidationError, verify_token
from app.security.permissions import Permission, principal_has_permission
from app.security.principal import PrincipalResolutionError, build_principal
from app.security.sdk_signing import SdkSigningError, verify_signature

_SIGNATURE_HEADER = "X-AgentGuard-Signature"
_TIMESTAMP_HEADER = "X-AgentGuard-Timestamp"
_ORGANIZATION_HEADER = "X-AgentGuard-Organization-Id"
_CLIENT_ID_HEADER = "X-AgentGuard-Client-Id"


class SdkAuthenticationError(HTTPException):
    def __init__(self, detail: str, status_code: int = status.HTTP_401_UNAUTHORIZED) -> None:
        super().__init__(status_code=status_code, detail=detail)


def _resolve_via_bearer_token(authorization_header: str) -> uuid.UUID:
    scheme, _, token = authorization_header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise SdkAuthenticationError("Authorization header must be a bearer token")
    try:
        claims = verify_token(token)
        principal = build_principal(claims)
    except (TokenValidationError, PrincipalResolutionError) as exc:
        raise SdkAuthenticationError(str(exc)) from exc
    if not principal_has_permission(principal.roles, Permission.CONNECTOR_ADMIN):
        raise SdkAuthenticationError(
            "principal lacks required permission: connector_admin",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return principal.organization_id


def _resolve_via_signature(request: Request, raw_body: bytes) -> uuid.UUID:
    organization_id_raw = request.headers.get(_ORGANIZATION_HEADER)
    timestamp = request.headers.get(_TIMESTAMP_HEADER)
    provided_signature = request.headers.get(_SIGNATURE_HEADER)
    if not organization_id_raw or not timestamp or not provided_signature:
        raise SdkAuthenticationError(
            "request is missing authentication: provide an Authorization bearer token, "
            f"or all of {_ORGANIZATION_HEADER}/{_TIMESTAMP_HEADER}/{_SIGNATURE_HEADER}"
        )
    try:
        organization_id = uuid.UUID(organization_id_raw)
    except ValueError as exc:
        raise SdkAuthenticationError(
            f"{_ORGANIZATION_HEADER} is not a valid UUID: {organization_id_raw!r}"
        ) from exc
    try:
        verify_signature(
            settings.sdk_registration_secret,
            organization_id=organization_id_raw,
            timestamp=timestamp,
            body=raw_body,
            provided_signature=provided_signature,
        )
    except SdkSigningError as exc:
        raise SdkAuthenticationError(str(exc)) from exc
    return organization_id


def resolve_sdk_organization(request: Request, raw_body: bytes) -> uuid.UUID:
    """Authenticate an SDK registration request and return the
    `organization_id` it is authorized to register entities into.

    Tries the bearer-token path first (a stronger credential than a shared
    secret) when an `Authorization` header is present; otherwise falls back
    to the HMAC signature headers. Raises `SdkAuthenticationError` (401, or
    403 for a bearer token that lacks `CONNECTOR_ADMIN`) if neither
    succeeds.
    """
    authorization_header = request.headers.get("Authorization")
    if authorization_header:
        return _resolve_via_bearer_token(authorization_header)
    return _resolve_via_signature(request, raw_body)


__all__ = ["SdkAuthenticationError", "resolve_sdk_organization"]
