"""Registry relationship graph API routes (AG-T019; ADR-0001: routers stay
thin, one service-method call per endpoint).

Same permission mapping as `app.api.v1.registry`: `Permission.READ` for the
query endpoint, `Permission.CONNECTOR_ADMIN` for creating an edge.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipalDep, OrganizationContextDep
from app.core.db import get_db
from app.core.org_scope import OrganizationScope
from app.domain.registry.models import RegistryRelationship
from app.schemas.registry import RegistryRelationshipCreate, RegistryRelationshipRead
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services import graph_service

router = APIRouter(prefix="/registry/relationships", tags=["registry-graph"])

DbDep = Annotated[Session, Depends(get_db)]
ReadPrincipalDep = Annotated[CurrentPrincipalDep, Depends(require_permission(Permission.READ))]
WritePrincipalDep = Annotated[
    CurrentPrincipalDep, Depends(require_permission(Permission.CONNECTOR_ADMIN))
]


@router.post("", response_model=RegistryRelationshipRead, status_code=status.HTTP_201_CREATED)
def create_relationship(
    payload: RegistryRelationshipCreate,
    _principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> RegistryRelationship:
    try:
        return graph_service.create_relationship(
            db,
            OrganizationScope(context),
            source_entity_type=payload.source_entity_type,
            source_entity_id=payload.source_entity_id,
            target_entity_type=payload.target_entity_type,
            target_entity_id=payload.target_entity_id,
            relationship_kind=payload.relationship_kind.value,
        )
    except graph_service.GraphError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/{entity_type}/{entity_id}", response_model=list[RegistryRelationshipRead])
def list_relationships_for_entity(
    entity_type: str,
    entity_id: uuid.UUID,
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> list[RegistryRelationship]:
    return graph_service.list_relationships_for_entity(
        db, OrganizationScope(context), entity_type, entity_id
    )
