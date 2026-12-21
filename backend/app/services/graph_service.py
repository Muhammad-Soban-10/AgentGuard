"""Registry relationship graph (AG-T019; ADR-0001's
`app/services/<module>_service.py`).

Relates any two of the seven registry entity kinds (AI systems, models,
agents, data sources, memory stores, MCP servers, tools) through one
generic `RegistryRelationship` edge table rather than a bespoke join table
per entity-type pair - see `app.domain.registry.models.RegistryRelationship`
for why. This module owns the one piece of business logic that generic
table alone cannot enforce: that both ends of an edge actually exist, and
belong to the caller's own organization, before the edge is persisted
(AG-T019's "referential-integrity tests" evidence).
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.domain.registry.models import RegistryRelationship
from app.repositories.base import OrganizationScopedRepository
from app.repositories.registry_repository import (
    AgentRegistryRepository,
    AISystemRepository,
    DataSourceRegistryRepository,
    McpServerRegistryRepository,
    MemoryStoreRegistryRepository,
    ModelRegistryRepository,
    RegistryRelationshipRepository,
    ToolRegistryRepository,
)


class GraphError(ValueError):
    """Raised when a relationship edge would reference an entity that does
    not exist in the caller's organization - a caller-facing 400/404, never
    a silently-created dangling edge."""


# Maps each `REGISTRY_ENTITY_TYPES` member to the repository that can look
# it up, so `_entity_exists` has one place to add a new entity kind's
# lookup rather than a growing if/elif chain.
_ENTITY_REPOSITORIES: dict[str, type[OrganizationScopedRepository[Any]]] = {
    "ai_system": AISystemRepository,
    "model_registry_entry": ModelRegistryRepository,
    "agent_registry_entry": AgentRegistryRepository,
    "data_source_registry_entry": DataSourceRegistryRepository,
    "memory_store_registry_entry": MemoryStoreRegistryRepository,
    "mcp_server_registry_entry": McpServerRegistryRepository,
    "tool_registry_entry": ToolRegistryRepository,
}


def _entity_exists(
    session: Session, scope: OrganizationScope, entity_type: str, entity_id: uuid.UUID
) -> bool:
    repository_cls = _ENTITY_REPOSITORIES.get(entity_type)
    if repository_cls is None:
        return False
    return repository_cls(session, scope).get(entity_id) is not None


def create_relationship(
    session: Session,
    scope: OrganizationScope,
    *,
    source_entity_type: str,
    source_entity_id: uuid.UUID,
    target_entity_type: str,
    target_entity_id: uuid.UUID,
    relationship_kind: str,
) -> RegistryRelationship:
    """Create one edge after confirming both ends exist, in this
    organization. A reference to an unknown id, another organization's row,
    or an id that exists under a *different* entity_type than claimed all
    fail identically - the caller learns "that entity does not exist here",
    never which distinction applies, mirroring the 404-not-403 posture the
    rest of the registry uses for cross-organization lookups."""
    if not _entity_exists(session, scope, source_entity_type, source_entity_id):
        raise GraphError(
            f"source entity {source_entity_type}:{source_entity_id} does not exist "
            "in this organization"
        )
    if not _entity_exists(session, scope, target_entity_type, target_entity_id):
        raise GraphError(
            f"target entity {target_entity_type}:{target_entity_id} does not exist "
            "in this organization"
        )
    instance = RegistryRelationship(
        source_entity_type=source_entity_type,
        source_entity_id=source_entity_id,
        target_entity_type=target_entity_type,
        target_entity_id=target_entity_id,
        relationship_kind=relationship_kind,
    )
    return RegistryRelationshipRepository(session, scope).add(instance)


def list_relationships_for_entity(
    session: Session, scope: OrganizationScope, entity_type: str, entity_id: uuid.UUID
) -> list[RegistryRelationship]:
    """All edges touching one entity, in either direction (AG-T019's "graph
    query" evidence)."""
    return RegistryRelationshipRepository(session, scope).list_for_entity(entity_type, entity_id)


__all__ = ["GraphError", "create_relationship", "list_relationships_for_entity"]
