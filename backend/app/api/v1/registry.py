"""Registry API routes (AG-T012-T018; ADR-0001: routers stay thin, one
service-method call per endpoint, no direct repository/SQL access here).

Permission mapping is a documented judgment call, same footing as AG-T007's
role matrix: `Permission.READ` for every list/get, `Permission.CONNECTOR_ADMIN`
for every create/update. None of the five AG-T007 categories is a perfect
"manage registered assets" fit; `CONNECTOR_ADMIN` ("connector/registry
configuration" per its docstring in `app/security/permissions.py`) is the
closest existing one, so registry writes are admin-only until a future task
introduces a finer-grained category.
"""

from __future__ import annotations

import uuid
from enum import Enum
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import CurrentPrincipalDep, OrganizationContextDep
from app.core.db import get_db
from app.core.errors import ERROR_RESPONSES
from app.core.org_scope import OrganizationScope
from app.core.pagination import Page, PageParamsDep, build_page
from app.domain.registry.models import (
    AgentRegistryEntry,
    AISystem,
    DataSourceRegistryEntry,
    McpServerRegistryEntry,
    MemoryStoreRegistryEntry,
    ModelRegistryEntry,
    ToolRegistryEntry,
)
from app.schemas.registry import (
    AgentRegistryEntryCreate,
    AgentRegistryEntryRead,
    AgentRegistryEntryUpdate,
    AISystemCreate,
    AISystemRead,
    AISystemUpdate,
    DataSourceRegistryEntryCreate,
    DataSourceRegistryEntryRead,
    DataSourceRegistryEntryUpdate,
    McpServerRegistryEntryCreate,
    McpServerRegistryEntryRead,
    McpServerRegistryEntryUpdate,
    MemoryStoreRegistryEntryCreate,
    MemoryStoreRegistryEntryRead,
    MemoryStoreRegistryEntryUpdate,
    ModelRegistryEntryCreate,
    ModelRegistryEntryRead,
    ModelRegistryEntryUpdate,
    RegistryChangeEventRead,
    ToolRegistryEntryCreate,
    ToolRegistryEntryRead,
    ToolRegistryEntryUpdate,
)
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services import registry_service

router = APIRouter(prefix="/registry", tags=["registry"])

DbDep = Annotated[Session, Depends(get_db)]
ReadPrincipalDep = Annotated[CurrentPrincipalDep, Depends(require_permission(Permission.READ))]
WritePrincipalDep = Annotated[
    CurrentPrincipalDep, Depends(require_permission(Permission.CONNECTOR_ADMIN))
]


def _not_found(entity: str, entity_id: uuid.UUID) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{entity} {entity_id} not found"
    )


def _model_kwargs(payload: BaseModel, *, exclude_unset: bool = False) -> dict[str, object]:
    """Convert a schema's fields to ORM constructor/assignment kwargs: plain
    Python types (`model_dump()`'s default mode, so `uuid.UUID` stays a
    `UUID` object rather than becoming a string) with any `StrEnum` member
    unwrapped to its plain `.value` - explicit rather than relying on a
    `StrEnum` member also happening to satisfy `isinstance(x, str)` when
    SQLAlchemy binds it."""
    return {
        key: (value.value if isinstance(value, Enum) else value)
        for key, value in payload.model_dump(exclude_unset=exclude_unset).items()
    }


# --- AI systems (AG-T012) ---------------------------------------------------


@router.get("/ai-systems", response_model=Page[AISystemRead], responses=ERROR_RESPONSES)
def list_ai_systems(
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
) -> Page[AISystemRead]:
    rows, total = registry_service.page_ai_systems(db, OrganizationScope(context), params)
    return build_page([AISystemRead.model_validate(row) for row in rows], total, params)


@router.post("/ai-systems", response_model=AISystemRead, status_code=status.HTTP_201_CREATED)
def create_ai_system(
    payload: AISystemCreate,
    _principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> AISystem:
    instance = AISystem(**_model_kwargs(payload))
    return registry_service.create_ai_system(db, OrganizationScope(context), instance)


@router.get("/ai-systems/{entity_id}", response_model=AISystemRead)
def get_ai_system(
    entity_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> AISystem:
    instance = registry_service.get_ai_system(db, OrganizationScope(context), entity_id)
    if instance is None:
        raise _not_found("ai_system", entity_id)
    return instance


@router.patch("/ai-systems/{entity_id}", response_model=AISystemRead)
def update_ai_system(
    entity_id: uuid.UUID,
    payload: AISystemUpdate,
    principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> AISystem:
    scope = OrganizationScope(context)
    instance = registry_service.get_ai_system(db, scope, entity_id)
    if instance is None:
        raise _not_found("ai_system", entity_id)
    changes = _model_kwargs(payload, exclude_unset=True)
    return registry_service.update_ai_system(db, scope, instance, changes, principal.subject)


# --- Model registry (AG-T013) -----------------------------------------------


@router.get("/models", response_model=Page[ModelRegistryEntryRead], responses=ERROR_RESPONSES)
def list_model_registry_entries(
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
) -> Page[ModelRegistryEntryRead]:
    rows, total = registry_service.page_model_registry_entries(
        db, OrganizationScope(context), params
    )
    return build_page([ModelRegistryEntryRead.model_validate(row) for row in rows], total, params)


@router.post("/models", response_model=ModelRegistryEntryRead, status_code=status.HTTP_201_CREATED)
def create_model_registry_entry(
    payload: ModelRegistryEntryCreate,
    _principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ModelRegistryEntry:
    instance = ModelRegistryEntry(**_model_kwargs(payload))
    return registry_service.create_model_registry_entry(db, OrganizationScope(context), instance)


@router.get("/models/{entity_id}", response_model=ModelRegistryEntryRead)
def get_model_registry_entry(
    entity_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> ModelRegistryEntry:
    instance = registry_service.get_model_registry_entry(db, OrganizationScope(context), entity_id)
    if instance is None:
        raise _not_found("model_registry_entry", entity_id)
    return instance


@router.patch("/models/{entity_id}", response_model=ModelRegistryEntryRead)
def update_model_registry_entry(
    entity_id: uuid.UUID,
    payload: ModelRegistryEntryUpdate,
    principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ModelRegistryEntry:
    scope = OrganizationScope(context)
    instance = registry_service.get_model_registry_entry(db, scope, entity_id)
    if instance is None:
        raise _not_found("model_registry_entry", entity_id)
    changes = _model_kwargs(payload, exclude_unset=True)
    return registry_service.update_model_registry_entry(
        db, scope, instance, changes, principal.subject
    )


# --- Agent registry (AG-T014) ------------------------------------------------


@router.get("/agents", response_model=Page[AgentRegistryEntryRead], responses=ERROR_RESPONSES)
def list_agent_registry_entries(
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
) -> Page[AgentRegistryEntryRead]:
    rows, total = registry_service.page_agent_registry_entries(
        db, OrganizationScope(context), params
    )
    return build_page([AgentRegistryEntryRead.model_validate(row) for row in rows], total, params)


@router.post("/agents", response_model=AgentRegistryEntryRead, status_code=status.HTTP_201_CREATED)
def create_agent_registry_entry(
    payload: AgentRegistryEntryCreate,
    _principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> AgentRegistryEntry:
    instance = AgentRegistryEntry(**_model_kwargs(payload))
    return registry_service.create_agent_registry_entry(db, OrganizationScope(context), instance)


@router.get("/agents/{entity_id}", response_model=AgentRegistryEntryRead)
def get_agent_registry_entry(
    entity_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> AgentRegistryEntry:
    instance = registry_service.get_agent_registry_entry(db, OrganizationScope(context), entity_id)
    if instance is None:
        raise _not_found("agent_registry_entry", entity_id)
    return instance


@router.patch("/agents/{entity_id}", response_model=AgentRegistryEntryRead)
def update_agent_registry_entry(
    entity_id: uuid.UUID,
    payload: AgentRegistryEntryUpdate,
    principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> AgentRegistryEntry:
    scope = OrganizationScope(context)
    instance = registry_service.get_agent_registry_entry(db, scope, entity_id)
    if instance is None:
        raise _not_found("agent_registry_entry", entity_id)
    changes = _model_kwargs(payload, exclude_unset=True)
    return registry_service.update_agent_registry_entry(
        db, scope, instance, changes, principal.subject
    )


@router.get("/agents/{entity_id}/history", response_model=list[RegistryChangeEventRead])
def get_agent_change_history(
    entity_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> list[object]:
    scope = OrganizationScope(context)
    if registry_service.get_agent_registry_entry(db, scope, entity_id) is None:
        raise _not_found("agent_registry_entry", entity_id)
    return list(registry_service.agent_change_history(db, scope, entity_id))


# --- Data source registry (AG-T015) -----------------------------------------


@router.get(
    "/data-sources", response_model=Page[DataSourceRegistryEntryRead], responses=ERROR_RESPONSES
)
def list_data_source_registry_entries(
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
) -> Page[DataSourceRegistryEntryRead]:
    rows, total = registry_service.page_data_source_registry_entries(
        db, OrganizationScope(context), params
    )
    return build_page(
        [DataSourceRegistryEntryRead.model_validate(row) for row in rows], total, params
    )


@router.post(
    "/data-sources",
    response_model=DataSourceRegistryEntryRead,
    status_code=status.HTTP_201_CREATED,
)
def create_data_source_registry_entry(
    payload: DataSourceRegistryEntryCreate,
    _principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> DataSourceRegistryEntry:
    instance = DataSourceRegistryEntry(**_model_kwargs(payload))
    return registry_service.create_data_source_registry_entry(
        db, OrganizationScope(context), instance
    )


@router.get("/data-sources/{entity_id}", response_model=DataSourceRegistryEntryRead)
def get_data_source_registry_entry(
    entity_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> DataSourceRegistryEntry:
    instance = registry_service.get_data_source_registry_entry(
        db, OrganizationScope(context), entity_id
    )
    if instance is None:
        raise _not_found("data_source_registry_entry", entity_id)
    return instance


@router.patch("/data-sources/{entity_id}", response_model=DataSourceRegistryEntryRead)
def update_data_source_registry_entry(
    entity_id: uuid.UUID,
    payload: DataSourceRegistryEntryUpdate,
    principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> DataSourceRegistryEntry:
    scope = OrganizationScope(context)
    instance = registry_service.get_data_source_registry_entry(db, scope, entity_id)
    if instance is None:
        raise _not_found("data_source_registry_entry", entity_id)
    changes = _model_kwargs(payload, exclude_unset=True)
    return registry_service.update_data_source_registry_entry(
        db, scope, instance, changes, principal.subject
    )


# --- Memory store registry (AG-T016) ------------------------------------------


@router.get(
    "/memory-stores", response_model=Page[MemoryStoreRegistryEntryRead], responses=ERROR_RESPONSES
)
def list_memory_store_registry_entries(
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
) -> Page[MemoryStoreRegistryEntryRead]:
    rows, total = registry_service.page_memory_store_registry_entries(
        db, OrganizationScope(context), params
    )
    return build_page(
        [MemoryStoreRegistryEntryRead.model_validate(row) for row in rows], total, params
    )


@router.post(
    "/memory-stores",
    response_model=MemoryStoreRegistryEntryRead,
    status_code=status.HTTP_201_CREATED,
)
def create_memory_store_registry_entry(
    payload: MemoryStoreRegistryEntryCreate,
    _principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> MemoryStoreRegistryEntry:
    instance = MemoryStoreRegistryEntry(**_model_kwargs(payload))
    return registry_service.create_memory_store_registry_entry(
        db, OrganizationScope(context), instance
    )


@router.get("/memory-stores/{entity_id}", response_model=MemoryStoreRegistryEntryRead)
def get_memory_store_registry_entry(
    entity_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> MemoryStoreRegistryEntry:
    instance = registry_service.get_memory_store_registry_entry(
        db, OrganizationScope(context), entity_id
    )
    if instance is None:
        raise _not_found("memory_store_registry_entry", entity_id)
    return instance


@router.patch("/memory-stores/{entity_id}", response_model=MemoryStoreRegistryEntryRead)
def update_memory_store_registry_entry(
    entity_id: uuid.UUID,
    payload: MemoryStoreRegistryEntryUpdate,
    principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> MemoryStoreRegistryEntry:
    scope = OrganizationScope(context)
    instance = registry_service.get_memory_store_registry_entry(db, scope, entity_id)
    if instance is None:
        raise _not_found("memory_store_registry_entry", entity_id)
    changes = _model_kwargs(payload, exclude_unset=True)
    return registry_service.update_memory_store_registry_entry(
        db, scope, instance, changes, principal.subject
    )


# --- MCP server registry (AG-T017) --------------------------------------------


@router.get(
    "/mcp-servers", response_model=Page[McpServerRegistryEntryRead], responses=ERROR_RESPONSES
)
def list_mcp_server_registry_entries(
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
) -> Page[McpServerRegistryEntryRead]:
    rows, total = registry_service.page_mcp_server_registry_entries(
        db, OrganizationScope(context), params
    )
    return build_page(
        [McpServerRegistryEntryRead.model_validate(row) for row in rows], total, params
    )


@router.post(
    "/mcp-servers", response_model=McpServerRegistryEntryRead, status_code=status.HTTP_201_CREATED
)
def create_mcp_server_registry_entry(
    payload: McpServerRegistryEntryCreate,
    _principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> McpServerRegistryEntry:
    instance = McpServerRegistryEntry(**_model_kwargs(payload))
    return registry_service.create_mcp_server_registry_entry(
        db, OrganizationScope(context), instance
    )


@router.get("/mcp-servers/{entity_id}", response_model=McpServerRegistryEntryRead)
def get_mcp_server_registry_entry(
    entity_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> McpServerRegistryEntry:
    instance = registry_service.get_mcp_server_registry_entry(
        db, OrganizationScope(context), entity_id
    )
    if instance is None:
        raise _not_found("mcp_server_registry_entry", entity_id)
    return instance


@router.patch("/mcp-servers/{entity_id}", response_model=McpServerRegistryEntryRead)
def update_mcp_server_registry_entry(
    entity_id: uuid.UUID,
    payload: McpServerRegistryEntryUpdate,
    principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> McpServerRegistryEntry:
    """Also the revocation path (AG-T017's "revocation tests" evidence): a
    PATCH with `{"trust_state": "revoked"}` is the only way to revoke an MCP
    server, and it produces the same `RegistryChangeEvent` audit trail as
    any other tracked-field update."""
    scope = OrganizationScope(context)
    instance = registry_service.get_mcp_server_registry_entry(db, scope, entity_id)
    if instance is None:
        raise _not_found("mcp_server_registry_entry", entity_id)
    changes = _model_kwargs(payload, exclude_unset=True)
    return registry_service.update_mcp_server_registry_entry(
        db, scope, instance, changes, principal.subject
    )


@router.get("/mcp-servers/{entity_id}/history", response_model=list[RegistryChangeEventRead])
def get_mcp_server_change_history(
    entity_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> list[object]:
    scope = OrganizationScope(context)
    if registry_service.get_mcp_server_registry_entry(db, scope, entity_id) is None:
        raise _not_found("mcp_server_registry_entry", entity_id)
    return list(registry_service.mcp_server_change_history(db, scope, entity_id))


# --- Tool registry (AG-T018) ---------------------------------------------------


@router.get("/tools", response_model=Page[ToolRegistryEntryRead], responses=ERROR_RESPONSES)
def list_tool_registry_entries(
    _principal: ReadPrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
    params: PageParamsDep,
) -> Page[ToolRegistryEntryRead]:
    rows, total = registry_service.page_tool_registry_entries(
        db, OrganizationScope(context), params
    )
    return build_page([ToolRegistryEntryRead.model_validate(row) for row in rows], total, params)


@router.post("/tools", response_model=ToolRegistryEntryRead, status_code=status.HTTP_201_CREATED)
def create_tool_registry_entry(
    payload: ToolRegistryEntryCreate,
    _principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ToolRegistryEntry:
    instance = ToolRegistryEntry(**payload.to_model_kwargs())
    return registry_service.create_tool_registry_entry(db, OrganizationScope(context), instance)


@router.get("/tools/{entity_id}", response_model=ToolRegistryEntryRead)
def get_tool_registry_entry(
    entity_id: uuid.UUID, _principal: ReadPrincipalDep, context: OrganizationContextDep, db: DbDep
) -> ToolRegistryEntry:
    instance = registry_service.get_tool_registry_entry(db, OrganizationScope(context), entity_id)
    if instance is None:
        raise _not_found("tool_registry_entry", entity_id)
    return instance


@router.patch("/tools/{entity_id}", response_model=ToolRegistryEntryRead)
def update_tool_registry_entry(
    entity_id: uuid.UUID,
    payload: ToolRegistryEntryUpdate,
    principal: WritePrincipalDep,
    context: OrganizationContextDep,
    db: DbDep,
) -> ToolRegistryEntry:
    scope = OrganizationScope(context)
    instance = registry_service.get_tool_registry_entry(db, scope, entity_id)
    if instance is None:
        raise _not_found("tool_registry_entry", entity_id)
    changes = _model_kwargs(payload, exclude_unset=True)
    return registry_service.update_tool_registry_entry(
        db, scope, instance, changes, principal.subject
    )
