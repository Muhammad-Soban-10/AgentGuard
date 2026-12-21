"""Generic registry import API route (AG-T020; ADR-0001: routers stay thin).

Write-permission-gated like every other registry mutation
(`Permission.CONNECTOR_ADMIN`, see `app.api.v1.registry`'s docstring for why).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipalDep, OrganizationContextDep
from app.core.db import get_db
from app.core.org_scope import OrganizationScope
from app.schemas.registry_import import (
    RegistryImportFailureRead,
    RegistryImportRequest,
    RegistryImportResultRead,
)
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services import registry_import_service

router = APIRouter(prefix="/registry/import", tags=["registry-import"])

DbDep = Annotated[Session, Depends(get_db)]
WritePrincipalDep = Annotated[
    CurrentPrincipalDep, Depends(require_permission(Permission.CONNECTOR_ADMIN))
]


@router.post("", response_model=RegistryImportResultRead, status_code=status.HTTP_200_OK)
def import_registry_records(
    payload: RegistryImportRequest,
    _principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> RegistryImportResultRead:
    try:
        records = (
            registry_import_service.parse_json_records(payload.content)
            if payload.format == "json"
            else registry_import_service.parse_csv_records(payload.content)
        )
        result = registry_import_service.import_records(
            db, OrganizationScope(context), entity_type=payload.entity_type, records=records
        )
    except registry_import_service.RegistryImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return RegistryImportResultRead(
        created=result.created,
        updated=result.updated,
        failed=[
            RegistryImportFailureRead(row_index=failure.row_index, error=failure.error)
            for failure in result.failed
        ],
    )
