"""Gateway client authentication (AG-T024).

ADR-0002: the gateway authenticates the *AI application/agent process*
calling it via separate gateway-client credentials, distinct from the OIDC
end-user tokens `api/` verifies for human/admin traffic (`backend/app/
security/oidc.py`). A gateway client is a shared-secret identity
(`X-Gateway-Client-Id` / `X-Gateway-Client-Secret` headers) bound to exactly
one organization in `Settings.gateway_clients` - see
`GatewayClientCredential` in `app/core/config.py` for why that binding
matters (it is what stops a client from submitting events into a tenant it
doesn't belong to, regardless of what `organization_id` a request claims).
"""

from __future__ import annotations

import hmac
import uuid
from dataclasses import dataclass

from fastapi import HTTPException, Request, status

from app.core.config import Settings

CLIENT_ID_HEADER = "X-Gateway-Client-Id"
CLIENT_SECRET_HEADER = "X-Gateway-Client-Secret"

# Used only as the right-hand side of a dummy `hmac.compare_digest` call
# when the client_id is unknown, so that path takes roughly the same time
# as the "known client_id, wrong secret" path instead of returning early
# and leaking, via timing, whether a given client_id is registered at all.
_UNKNOWN_CLIENT_PLACEHOLDER_SECRET = b"unknown-gateway-client-placeholder-secret"


class GatewayClientAuthError(HTTPException):
    """A gateway client could not be authenticated. Always maps to 401 -
    unlike `GatewayClientAuthorizationError`, this means "I don't know who
    you are", not "I know who you are, but you can't do that"."""

    def __init__(self, detail: str) -> None:
        super().__init__(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)


class GatewayClientAuthorizationError(HTTPException):
    """A gateway client authenticated successfully but is not authorized for
    the organization it is trying to act on. Always maps to 403."""

    def __init__(self, detail: str) -> None:
        super().__init__(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


@dataclass(frozen=True)
class GatewayClientIdentity:
    """The authenticated identity of a gateway client: which client it is,
    and the single organization it is allowed to act on."""

    client_id: str
    organization_id: uuid.UUID


def resolve_gateway_client(request: Request, *, settings: Settings) -> GatewayClientIdentity:
    """Authenticate the caller of a gateway endpoint from its client-id/
    client-secret headers. Raises `GatewayClientAuthError` (401) on any
    failure - missing headers, an unknown client id, or a wrong secret -
    without distinguishing which in the response, so a caller probing for
    valid client ids can't learn anything from the failure reason."""
    client_id = request.headers.get(CLIENT_ID_HEADER)
    client_secret = request.headers.get(CLIENT_SECRET_HEADER)
    if not client_id or not client_secret:
        raise GatewayClientAuthError(
            f"{CLIENT_ID_HEADER} and {CLIENT_SECRET_HEADER} headers are both required"
        )

    credential = settings.gateway_clients.get(client_id)
    if credential is None:
        # Dummy comparison so this path costs about the same as a wrong
        # secret for a *known* client_id below - see the module-level
        # constant's docstring.
        hmac.compare_digest(client_secret.encode(), _UNKNOWN_CLIENT_PLACEHOLDER_SECRET)
        raise GatewayClientAuthError("unknown gateway client")

    if not hmac.compare_digest(client_secret.encode(), credential.secret.encode()):
        raise GatewayClientAuthError("invalid gateway client secret")

    return GatewayClientIdentity(client_id=client_id, organization_id=credential.organization_id)


def require_client_authorized_for_organization(
    identity: GatewayClientIdentity, organization_id: uuid.UUID
) -> None:
    """Enforce that an authenticated client is only ever acting on the one
    organization it is bound to - called after the request envelope
    (AG-T023) has been parsed, with `envelope.organization_id`."""
    if identity.organization_id != organization_id:
        raise GatewayClientAuthorizationError(
            "gateway client is not authorized for this organization_id"
        )


__all__ = [
    "CLIENT_ID_HEADER",
    "CLIENT_SECRET_HEADER",
    "GatewayClientAuthError",
    "GatewayClientAuthorizationError",
    "GatewayClientIdentity",
    "require_client_authorized_for_organization",
    "resolve_gateway_client",
]
