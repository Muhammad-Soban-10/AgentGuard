"""SDK self-registration API route (AG-T021; ADR-0001: routers stay thin).

Deliberately outside `app.api.v1.registry`'s `OrganizationContextDep`/
`CurrentPrincipalDep` dependency chain: AG-T021 authenticates callers one of
two ways (see `app.security.sdk_auth`) rather than always requiring a human
OIDC bearer token, so this router reads the raw request body itself and
resolves the caller before parsing it as JSON - a signed request's body must
be verified byte-for-byte against its signature, which a FastAPI
`response_model`-style auto-parse would already have consumed/reserialized.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.identifiers import IdentifierError, validate_correlation_id
from app.core.org_scope import OrganizationContext, OrganizationScope
from app.schemas.registry import AgentRegistryEntryRead, AISystemRead
from app.schemas.sdk_registration import SdkRegistrationRequest, SdkRegistrationResponse
from app.security.sdk_auth import resolve_sdk_organization
from app.services import sdk_registration_service

router = APIRouter(prefix="/registry/sdk", tags=["registry-sdk"])

DbDep = Annotated[Session, Depends(get_db)]

_READ_SCHEMAS: dict[str, type[BaseModel]] = {
    "ai_system": AISystemRead,
    "agent_registry_entry": AgentRegistryEntryRead,
}


@router.post("/register", response_model=SdkRegistrationResponse, status_code=status.HTTP_200_OK)
async def register_from_sdk(request: Request, db: DbDep) -> SdkRegistrationResponse:
    raw_body = await request.body()
    # Authenticates (bearer token or HMAC signature) before the body is
    # parsed as JSON, per this module's docstring.
    organization_id = resolve_sdk_organization(request, raw_body)

    try:
        payload = SdkRegistrationRequest.model_validate_json(raw_body)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    if payload.correlation_id is not None:
        try:
            validate_correlation_id(payload.correlation_id)
        except IdentifierError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from exc

    scope = OrganizationScope(OrganizationContext(organization_id))
    try:
        entity, created = sdk_registration_service.register_from_sdk(
            db,
            scope,
            entity_type=payload.entity_type,
            external_id=payload.external_id,
            attributes=payload.attributes,
        )
    except sdk_registration_service.SdkRegistrationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    read_schema = _READ_SCHEMAS[payload.entity_type]
    return SdkRegistrationResponse(
        entity_type=payload.entity_type,
        created=created,
        entity=read_schema.model_validate(entity).model_dump(mode="json"),
    )
