"""Registry repositories (AG-T012-T015; ADR-0001's
`app/repositories/<module>_repository.py`).

Each is a thin, named subclass of `OrganizationScopedRepository` - all the
actual CRUD/scoping logic lives in the shared base (AG-T005); a named
subclass per entity exists so call sites and type signatures read as
"the AI system repository" rather than a bare generic instantiation, and so
each can grow entity-specific query helpers later without touching the base.
"""

from __future__ import annotations

from app.domain.registry.models import (
    AgentRegistryEntry,
    AISystem,
    DataSourceRegistryEntry,
    McpServerRegistryEntry,
    MemoryStoreRegistryEntry,
    ModelRegistryEntry,
    RegistryChangeEvent,
    RegistryRelationship,
    ToolRegistryEntry,
)
from app.repositories.base import OrganizationScopedRepository


class AISystemRepository(OrganizationScopedRepository[AISystem]):
    model = AISystem


class ModelRegistryRepository(OrganizationScopedRepository[ModelRegistryEntry]):
    model = ModelRegistryEntry


class AgentRegistryRepository(OrganizationScopedRepository[AgentRegistryEntry]):
    model = AgentRegistryEntry


class DataSourceRegistryRepository(OrganizationScopedRepository[DataSourceRegistryEntry]):
    model = DataSourceRegistryEntry


class MemoryStoreRegistryRepository(OrganizationScopedRepository[MemoryStoreRegistryEntry]):
    model = MemoryStoreRegistryEntry


class McpServerRegistryRepository(OrganizationScopedRepository[McpServerRegistryEntry]):
    model = McpServerRegistryEntry


class ToolRegistryRepository(OrganizationScopedRepository[ToolRegistryEntry]):
    model = ToolRegistryEntry


class RegistryChangeEventRepository(OrganizationScopedRepository[RegistryChangeEvent]):
    model = RegistryChangeEvent

    def list_for_entity(self, entity_id: object) -> list[RegistryChangeEvent]:
        return [event for event in self.list_all() if event.entity_id == entity_id]


class RegistryRelationshipRepository(OrganizationScopedRepository[RegistryRelationship]):
    model = RegistryRelationship

    def list_for_entity(self, entity_type: str, entity_id: object) -> list[RegistryRelationship]:
        """All edges touching one entity, in either direction (AG-T019's
        "graph query" evidence) - a caller looking up an entity's neighbours
        should not have to know or care whether it happens to be a
        `source_entity` or `target_entity` on any given edge."""
        return [
            edge
            for edge in self.list_all()
            if (edge.source_entity_type == entity_type and edge.source_entity_id == entity_id)
            or (edge.target_entity_type == entity_type and edge.target_entity_id == entity_id)
        ]


__all__ = [
    "AISystemRepository",
    "AgentRegistryRepository",
    "DataSourceRegistryRepository",
    "McpServerRegistryRepository",
    "MemoryStoreRegistryRepository",
    "ModelRegistryRepository",
    "RegistryChangeEventRepository",
    "RegistryRelationshipRepository",
    "ToolRegistryRepository",
]
