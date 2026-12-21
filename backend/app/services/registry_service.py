"""Registry orchestration (AG-T012-T018; ADR-0001's
`app/services/<module>_service.py`).

Routers call exactly one of these functions per request (ADR-0001: "routers
stay thin ... call one service method"). Every entity's create/update flow
funnels through the same two shared helpers so the audit-trail behaviour
(`RegistryChangeEvent`, AG-T014's "change-history" evidence) is identical
across all four registries rather than reimplemented per entity - a bug
fixed once here is fixed everywhere.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.core.pagination import PageParams
from app.domain.registry.models import (
    AgentRegistryEntry,
    AISystem,
    DataSourceRegistryEntry,
    McpServerRegistryEntry,
    MemoryStoreRegistryEntry,
    ModelRegistryEntry,
    RegistryChangeEvent,
    ToolRegistryEntry,
)
from app.repositories.registry_repository import (
    AgentRegistryRepository,
    AISystemRepository,
    DataSourceRegistryRepository,
    McpServerRegistryRepository,
    MemoryStoreRegistryRepository,
    ModelRegistryRepository,
    RegistryChangeEventRepository,
    ToolRegistryRepository,
)

# Fields whose changes are worth an audit trail entry, per entity type.
# Deliberately governance/trust fields only - `updated_at`/`version` already
# change on every update and would just add noise, and free-text fields
# (purpose, approved_use) can be arbitrarily long/sensitive for an audit row.
_TRACKED_FIELDS: dict[str, tuple[str, ...]] = {
    "ai_system": ("lifecycle_state", "trust_state", "owner"),
    "model_registry_entry": ("lifecycle_state", "trust_state"),
    "agent_registry_entry": ("lifecycle_state", "owner"),
    "data_source_registry_entry": ("trust_state", "acl_mode", "owner"),
    "memory_store_registry_entry": ("trust_state", "compartment", "owner"),
    # `trust_state` is deliberately tracked here: revocation (AG-T017's
    # evidence) is modeled as a trust_state -> REVOKED transition, so it
    # must produce an audit entry the same way every other status change does.
    "mcp_server_registry_entry": ("trust_state", "owner"),
    "tool_registry_entry": ("side_effect_class", "risk_default", "mcp_server_id"),
}


def _record_change_event(
    change_repo: RegistryChangeEventRepository,
    *,
    entity_type: str,
    entity_id: uuid.UUID,
    field: str,
    old_value: object,
    new_value: object,
    changed_by: str,
) -> RegistryChangeEvent:
    return change_repo.add(
        RegistryChangeEvent(
            entity_type=entity_type,
            entity_id=entity_id,
            field=field,
            old_value=None if old_value is None else str(old_value),
            new_value=None if new_value is None else str(new_value),
            changed_by=changed_by,
        )
    )


def apply_tracked_changes(
    change_repo: RegistryChangeEventRepository,
    *,
    instance: Any,
    entity_type: str,
    changes: dict[str, object],
    changed_by: str,
) -> Any:
    """Apply `changes` (field -> new value) onto `instance`, recording a
    `RegistryChangeEvent` for each tracked field that actually changed value,
    then bump the optimistic-concurrency `version` counter. Does not persist
    - the caller's repository `.save(instance)` (or `.add()` for a new row)
    does that, so this stays a pure in-memory step that is easy to unit test
    without a database.
    """
    tracked = _TRACKED_FIELDS.get(entity_type, ())
    for field, new_value in changes.items():
        old_value = getattr(instance, field)
        if field in tracked and old_value != new_value:
            _record_change_event(
                change_repo,
                entity_type=entity_type,
                entity_id=instance.id,
                field=field,
                old_value=old_value,
                new_value=new_value,
                changed_by=changed_by,
            )
        setattr(instance, field, new_value)
    instance.version += 1
    return instance


def change_history_for(
    change_repo: RegistryChangeEventRepository, entity_id: uuid.UUID
) -> list[RegistryChangeEvent]:
    return change_repo.list_for_entity(entity_id)


# --- AI systems (AG-T012) ---------------------------------------------------


def list_ai_systems(session: Session, scope: OrganizationScope) -> list[AISystem]:
    return AISystemRepository(session, scope).list_all()


def page_ai_systems(
    session: Session, scope: OrganizationScope, params: PageParams
) -> tuple[list[AISystem], int]:
    """One organization-scoped page of AISystem rows (spec §5.4).

    The unpaginated `list_ai_systems` is kept for internal callers
    (seeding, assurance, correlation) that genuinely need every row;
    the HTTP route uses this one so a caller can never force an
    unbounded scan of a large registry."""
    return AISystemRepository(session, scope).list_page(params)


def get_ai_system(
    session: Session, scope: OrganizationScope, entity_id: uuid.UUID
) -> AISystem | None:
    return AISystemRepository(session, scope).get(entity_id)


def create_ai_system(session: Session, scope: OrganizationScope, instance: AISystem) -> AISystem:
    return AISystemRepository(session, scope).add(instance)


def update_ai_system(
    session: Session,
    scope: OrganizationScope,
    instance: AISystem,
    changes: dict[str, object],
    changed_by: str,
) -> AISystem:
    change_repo = RegistryChangeEventRepository(session, scope)
    apply_tracked_changes(
        change_repo,
        instance=instance,
        entity_type="ai_system",
        changes=changes,
        changed_by=changed_by,
    )
    return AISystemRepository(session, scope).save(instance)


# --- Model registry (AG-T013) -----------------------------------------------


def list_model_registry_entries(
    session: Session, scope: OrganizationScope
) -> list[ModelRegistryEntry]:
    return ModelRegistryRepository(session, scope).list_all()


def page_model_registry_entries(
    session: Session, scope: OrganizationScope, params: PageParams
) -> tuple[list[ModelRegistryEntry], int]:
    """One organization-scoped page of ModelRegistryEntry rows (spec §5.4).

    The unpaginated `list_model_registry_entries` is kept for internal callers
    (seeding, assurance, correlation) that genuinely need every row;
    the HTTP route uses this one so a caller can never force an
    unbounded scan of a large registry."""
    return ModelRegistryRepository(session, scope).list_page(params)


def get_model_registry_entry(
    session: Session, scope: OrganizationScope, entity_id: uuid.UUID
) -> ModelRegistryEntry | None:
    return ModelRegistryRepository(session, scope).get(entity_id)


def create_model_registry_entry(
    session: Session, scope: OrganizationScope, instance: ModelRegistryEntry
) -> ModelRegistryEntry:
    return ModelRegistryRepository(session, scope).add(instance)


def update_model_registry_entry(
    session: Session,
    scope: OrganizationScope,
    instance: ModelRegistryEntry,
    changes: dict[str, object],
    changed_by: str,
) -> ModelRegistryEntry:
    change_repo = RegistryChangeEventRepository(session, scope)
    apply_tracked_changes(
        change_repo,
        instance=instance,
        entity_type="model_registry_entry",
        changes=changes,
        changed_by=changed_by,
    )
    return ModelRegistryRepository(session, scope).save(instance)


# --- Agent registry (AG-T014) ------------------------------------------------


def list_agent_registry_entries(
    session: Session, scope: OrganizationScope
) -> list[AgentRegistryEntry]:
    return AgentRegistryRepository(session, scope).list_all()


def page_agent_registry_entries(
    session: Session, scope: OrganizationScope, params: PageParams
) -> tuple[list[AgentRegistryEntry], int]:
    """One organization-scoped page of AgentRegistryEntry rows (spec §5.4).

    The unpaginated `list_agent_registry_entries` is kept for internal callers
    (seeding, assurance, correlation) that genuinely need every row;
    the HTTP route uses this one so a caller can never force an
    unbounded scan of a large registry."""
    return AgentRegistryRepository(session, scope).list_page(params)


def get_agent_registry_entry(
    session: Session, scope: OrganizationScope, entity_id: uuid.UUID
) -> AgentRegistryEntry | None:
    return AgentRegistryRepository(session, scope).get(entity_id)


def create_agent_registry_entry(
    session: Session, scope: OrganizationScope, instance: AgentRegistryEntry
) -> AgentRegistryEntry:
    return AgentRegistryRepository(session, scope).add(instance)


def update_agent_registry_entry(
    session: Session,
    scope: OrganizationScope,
    instance: AgentRegistryEntry,
    changes: dict[str, object],
    changed_by: str,
) -> AgentRegistryEntry:
    change_repo = RegistryChangeEventRepository(session, scope)
    apply_tracked_changes(
        change_repo,
        instance=instance,
        entity_type="agent_registry_entry",
        changes=changes,
        changed_by=changed_by,
    )
    return AgentRegistryRepository(session, scope).save(instance)


def agent_change_history(
    session: Session, scope: OrganizationScope, entity_id: uuid.UUID
) -> list[RegistryChangeEvent]:
    return change_history_for(RegistryChangeEventRepository(session, scope), entity_id)


# --- Data source registry (AG-T015) -----------------------------------------


def list_data_source_registry_entries(
    session: Session, scope: OrganizationScope
) -> list[DataSourceRegistryEntry]:
    return DataSourceRegistryRepository(session, scope).list_all()


def page_data_source_registry_entries(
    session: Session, scope: OrganizationScope, params: PageParams
) -> tuple[list[DataSourceRegistryEntry], int]:
    """One organization-scoped page of DataSourceRegistryEntry rows (spec §5.4).

    The unpaginated `list_data_source_registry_entries` is kept for internal callers
    (seeding, assurance, correlation) that genuinely need every row;
    the HTTP route uses this one so a caller can never force an
    unbounded scan of a large registry."""
    return DataSourceRegistryRepository(session, scope).list_page(params)


def get_data_source_registry_entry(
    session: Session, scope: OrganizationScope, entity_id: uuid.UUID
) -> DataSourceRegistryEntry | None:
    return DataSourceRegistryRepository(session, scope).get(entity_id)


def create_data_source_registry_entry(
    session: Session, scope: OrganizationScope, instance: DataSourceRegistryEntry
) -> DataSourceRegistryEntry:
    return DataSourceRegistryRepository(session, scope).add(instance)


def update_data_source_registry_entry(
    session: Session,
    scope: OrganizationScope,
    instance: DataSourceRegistryEntry,
    changes: dict[str, object],
    changed_by: str,
) -> DataSourceRegistryEntry:
    change_repo = RegistryChangeEventRepository(session, scope)
    apply_tracked_changes(
        change_repo,
        instance=instance,
        entity_type="data_source_registry_entry",
        changes=changes,
        changed_by=changed_by,
    )
    return DataSourceRegistryRepository(session, scope).save(instance)


# --- Memory store registry (AG-T016) -----------------------------------------


def list_memory_store_registry_entries(
    session: Session, scope: OrganizationScope
) -> list[MemoryStoreRegistryEntry]:
    return MemoryStoreRegistryRepository(session, scope).list_all()


def page_memory_store_registry_entries(
    session: Session, scope: OrganizationScope, params: PageParams
) -> tuple[list[MemoryStoreRegistryEntry], int]:
    """One organization-scoped page of MemoryStoreRegistryEntry rows (spec §5.4).

    The unpaginated `list_memory_store_registry_entries` is kept for internal callers
    (seeding, assurance, correlation) that genuinely need every row;
    the HTTP route uses this one so a caller can never force an
    unbounded scan of a large registry."""
    return MemoryStoreRegistryRepository(session, scope).list_page(params)


def get_memory_store_registry_entry(
    session: Session, scope: OrganizationScope, entity_id: uuid.UUID
) -> MemoryStoreRegistryEntry | None:
    return MemoryStoreRegistryRepository(session, scope).get(entity_id)


def create_memory_store_registry_entry(
    session: Session, scope: OrganizationScope, instance: MemoryStoreRegistryEntry
) -> MemoryStoreRegistryEntry:
    return MemoryStoreRegistryRepository(session, scope).add(instance)


def update_memory_store_registry_entry(
    session: Session,
    scope: OrganizationScope,
    instance: MemoryStoreRegistryEntry,
    changes: dict[str, object],
    changed_by: str,
) -> MemoryStoreRegistryEntry:
    change_repo = RegistryChangeEventRepository(session, scope)
    apply_tracked_changes(
        change_repo,
        instance=instance,
        entity_type="memory_store_registry_entry",
        changes=changes,
        changed_by=changed_by,
    )
    return MemoryStoreRegistryRepository(session, scope).save(instance)


# --- MCP server registry (AG-T017) --------------------------------------------


def list_mcp_server_registry_entries(
    session: Session, scope: OrganizationScope
) -> list[McpServerRegistryEntry]:
    return McpServerRegistryRepository(session, scope).list_all()


def page_mcp_server_registry_entries(
    session: Session, scope: OrganizationScope, params: PageParams
) -> tuple[list[McpServerRegistryEntry], int]:
    """One organization-scoped page of McpServerRegistryEntry rows (spec §5.4).

    The unpaginated `list_mcp_server_registry_entries` is kept for internal callers
    (seeding, assurance, correlation) that genuinely need every row;
    the HTTP route uses this one so a caller can never force an
    unbounded scan of a large registry."""
    return McpServerRegistryRepository(session, scope).list_page(params)


def get_mcp_server_registry_entry(
    session: Session, scope: OrganizationScope, entity_id: uuid.UUID
) -> McpServerRegistryEntry | None:
    return McpServerRegistryRepository(session, scope).get(entity_id)


def create_mcp_server_registry_entry(
    session: Session, scope: OrganizationScope, instance: McpServerRegistryEntry
) -> McpServerRegistryEntry:
    return McpServerRegistryRepository(session, scope).add(instance)


def update_mcp_server_registry_entry(
    session: Session,
    scope: OrganizationScope,
    instance: McpServerRegistryEntry,
    changes: dict[str, object],
    changed_by: str,
) -> McpServerRegistryEntry:
    change_repo = RegistryChangeEventRepository(session, scope)
    apply_tracked_changes(
        change_repo,
        instance=instance,
        entity_type="mcp_server_registry_entry",
        changes=changes,
        changed_by=changed_by,
    )
    return McpServerRegistryRepository(session, scope).save(instance)


def mcp_server_change_history(
    session: Session, scope: OrganizationScope, entity_id: uuid.UUID
) -> list[RegistryChangeEvent]:
    return change_history_for(RegistryChangeEventRepository(session, scope), entity_id)


# --- Tool registry (AG-T018) ---------------------------------------------------


def list_tool_registry_entries(
    session: Session, scope: OrganizationScope
) -> list[ToolRegistryEntry]:
    return ToolRegistryRepository(session, scope).list_all()


def page_tool_registry_entries(
    session: Session, scope: OrganizationScope, params: PageParams
) -> tuple[list[ToolRegistryEntry], int]:
    """One organization-scoped page of ToolRegistryEntry rows (spec §5.4).

    The unpaginated `list_tool_registry_entries` is kept for internal callers
    (seeding, assurance, correlation) that genuinely need every row;
    the HTTP route uses this one so a caller can never force an
    unbounded scan of a large registry."""
    return ToolRegistryRepository(session, scope).list_page(params)


def get_tool_registry_entry(
    session: Session, scope: OrganizationScope, entity_id: uuid.UUID
) -> ToolRegistryEntry | None:
    return ToolRegistryRepository(session, scope).get(entity_id)


def create_tool_registry_entry(
    session: Session, scope: OrganizationScope, instance: ToolRegistryEntry
) -> ToolRegistryEntry:
    return ToolRegistryRepository(session, scope).add(instance)


def update_tool_registry_entry(
    session: Session,
    scope: OrganizationScope,
    instance: ToolRegistryEntry,
    changes: dict[str, object],
    changed_by: str,
) -> ToolRegistryEntry:
    change_repo = RegistryChangeEventRepository(session, scope)
    apply_tracked_changes(
        change_repo,
        instance=instance,
        entity_type="tool_registry_entry",
        changes=changes,
        changed_by=changed_by,
    )
    return ToolRegistryRepository(session, scope).save(instance)


__all__: list[str] = [
    "agent_change_history",
    "apply_tracked_changes",
    "change_history_for",
    "create_agent_registry_entry",
    "create_ai_system",
    "create_data_source_registry_entry",
    "create_mcp_server_registry_entry",
    "create_memory_store_registry_entry",
    "create_model_registry_entry",
    "create_tool_registry_entry",
    "get_agent_registry_entry",
    "get_ai_system",
    "get_data_source_registry_entry",
    "get_mcp_server_registry_entry",
    "get_memory_store_registry_entry",
    "get_model_registry_entry",
    "get_tool_registry_entry",
    "list_agent_registry_entries",
    "list_ai_systems",
    "list_data_source_registry_entries",
    "list_mcp_server_registry_entries",
    "list_memory_store_registry_entries",
    "list_model_registry_entries",
    "list_tool_registry_entries",
    "mcp_server_change_history",
    "update_agent_registry_entry",
    "update_ai_system",
    "update_data_source_registry_entry",
    "update_mcp_server_registry_entry",
    "update_memory_store_registry_entry",
    "update_model_registry_entry",
    "update_tool_registry_entry",
]
