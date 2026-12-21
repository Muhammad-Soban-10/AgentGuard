"""AI Asset/Agent Registry entities (AG-T012-T019; spec module 1, ADR-0001).

Every entity here is organization-owned (`CommonEntityMixin`) and must only
ever be created/queried through `OrganizationScope`
(`app/repositories/registry_repository.py`), same as `Workspace` (AG-T005).

Status columns (`lifecycle_state`, `trust_state`, `environment`, ...) are
plain `String` columns holding a `StrEnum` member's `.value` - not a native
Postgres `ENUM` type - for the same dialect-portability reason
`CommonEntityMixin` uses `Uuid`/`JSON` instead of Postgres-only types
(AG-T005): these models must keep working against the throwaway SQLite
engine the test suite and the Alembic migration harness (AG-T008) use.
`app.schemas.registry`'s Pydantic schemas are what actually constrain a
caller to a real enum member; the `@validates` hooks below are a
defense-in-depth backstop against anything that bypasses the schema layer
(a raw repository call, a future data-import path).
"""

from __future__ import annotations

import uuid
from enum import StrEnum

from sqlalchemy import JSON, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.db import Base
from app.core.identifiers import IdentifierError, validate_version_label
from app.core.models import CommonEntityMixin
from app.domain.registry.enums import (
    AclMode,
    DataClass,
    Environment,
    LifecycleState,
    McpTransport,
    MemoryType,
    RelationshipKind,
    RiskLevel,
    SideEffectClass,
    TrustState,
)


def _validate_enum_member(enum_cls: type[StrEnum], field: str, value: str) -> str:
    try:
        enum_cls(value)
    except ValueError as exc:
        allowed = ", ".join(member.value for member in enum_cls)
        raise IdentifierError(f"{field} {value!r} must be one of: {allowed}") from exc
    return value


class AISystem(CommonEntityMixin, Base):
    """An AI application/system under governance (AG-T012): what it's for,
    where it runs, who owns it, what use is approved, and whether it's
    currently trusted."""

    __tablename__ = "ai_systems"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_ai_system_org_name"),)

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    environment: Mapped[str] = mapped_column(String(32), nullable=False)
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    approved_use: Mapped[str | None] = mapped_column(Text, nullable=True)
    lifecycle_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default=LifecycleState.DRAFT.value
    )
    trust_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default=TrustState.UNTRUSTED.value
    )

    @validates("environment")
    def _validate_environment(self, _key: str, value: str) -> str:
        return _validate_enum_member(Environment, "environment", value)

    @validates("lifecycle_state")
    def _validate_lifecycle_state(self, _key: str, value: str) -> str:
        return _validate_enum_member(LifecycleState, "lifecycle_state", value)

    @validates("trust_state")
    def _validate_trust_state(self, _key: str, value: str) -> str:
        return _validate_enum_member(TrustState, "trust_state", value)


class ModelRegistryEntry(CommonEntityMixin, Base):
    """A specific provider/model/version combination under governance
    (AG-T013) - deliberately provider-metadata only (name, version label);
    provider SDK types/clients belong in `app/connectors/`, never here
    (ADR-0001)."""

    __tablename__ = "model_registry_entries"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "provider",
            "model_name",
            "version_label",
            name="uq_model_registry_identity",
        ),
    )

    ai_system_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    provider: Mapped[str] = mapped_column(String(255), nullable=False)
    model_name: Mapped[str] = mapped_column(String(255), nullable=False)
    version_label: Mapped[str] = mapped_column(String(100), nullable=False)
    lifecycle_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default=LifecycleState.DRAFT.value
    )
    trust_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default=TrustState.UNTRUSTED.value
    )

    @validates("version_label")
    def _validate_version_label(self, _key: str, value: str) -> str:
        return validate_version_label(value)

    @validates("lifecycle_state")
    def _validate_lifecycle_state(self, _key: str, value: str) -> str:
        return _validate_enum_member(LifecycleState, "lifecycle_state", value)

    @validates("trust_state")
    def _validate_trust_state(self, _key: str, value: str) -> str:
        return _validate_enum_member(TrustState, "trust_state", value)


class AgentRegistryEntry(CommonEntityMixin, Base):
    """An autonomous/agentic identity under governance (AG-T014): its
    framework, owner, purpose, environment, and lifecycle state. Lifecycle
    transitions on this entity are audited via `RegistryChangeEvent` (the
    "change-history" evidence this task requires) - see
    `app/services/registry_service.py`."""

    __tablename__ = "agent_registry_entries"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_agent_org_name"),)

    ai_system_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    framework: Mapped[str] = mapped_column(String(255), nullable=False)
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    environment: Mapped[str] = mapped_column(String(32), nullable=False)
    lifecycle_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default=LifecycleState.DRAFT.value
    )

    @validates("environment")
    def _validate_environment(self, _key: str, value: str) -> str:
        return _validate_enum_member(Environment, "environment", value)

    @validates("lifecycle_state")
    def _validate_lifecycle_state(self, _key: str, value: str) -> str:
        return _validate_enum_member(LifecycleState, "lifecycle_state", value)


class DataSourceRegistryEntry(CommonEntityMixin, Base):
    """A RAG/context data source under governance (AG-T015): its data
    classification, how its own ACLs are treated, owner, and trust state."""

    __tablename__ = "data_source_registry_entries"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_data_source_org_name"),)

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    data_class: Mapped[str] = mapped_column(String(32), nullable=False)
    acl_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    trust_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default=TrustState.UNTRUSTED.value
    )

    @validates("data_class")
    def _validate_data_class(self, _key: str, value: str) -> str:
        return _validate_enum_member(DataClass, "data_class", value)

    @validates("acl_mode")
    def _validate_acl_mode(self, _key: str, value: str) -> str:
        return _validate_enum_member(AclMode, "acl_mode", value)

    @validates("trust_state")
    def _validate_trust_state(self, _key: str, value: str) -> str:
        return _validate_enum_member(TrustState, "trust_state", value)


class MemoryStoreRegistryEntry(CommonEntityMixin, Base):
    """A registered agent/AI-system memory store (AG-T016): what kind of
    memory it holds, how long it is retained, which isolation compartment
    it belongs to, and whether it is currently trusted."""

    __tablename__ = "memory_store_registry_entries"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_memory_store_org_name"),)

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    memory_type: Mapped[str] = mapped_column(String(32), nullable=False)
    retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    compartment: Mapped[str] = mapped_column(String(255), nullable=False)
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    trust_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default=TrustState.UNTRUSTED.value
    )

    @validates("memory_type")
    def _validate_memory_type(self, _key: str, value: str) -> str:
        return _validate_enum_member(MemoryType, "memory_type", value)

    @validates("trust_state")
    def _validate_trust_state(self, _key: str, value: str) -> str:
        return _validate_enum_member(TrustState, "trust_state", value)


class McpServerRegistryEntry(CommonEntityMixin, Base):
    """A registered MCP server (AG-T017): its endpoint reference, transport,
    owner, and current trust status. Revocation is modeled as a
    `trust_state` transition to `TrustState.REVOKED` (tracked by
    `RegistryChangeEvent`, same as every other registry's audit trail) -
    there is deliberately no separate "revoked" boolean/table, so revocation
    history lives in the one place every other registry's history does."""

    __tablename__ = "mcp_server_registry_entries"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_mcp_server_org_name"),)

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    endpoint_reference: Mapped[str] = mapped_column(String(2048), nullable=False)
    transport: Mapped[str] = mapped_column(String(32), nullable=False)
    owner: Mapped[str] = mapped_column(String(255), nullable=False)
    trust_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default=TrustState.UNTRUSTED.value
    )

    @validates("transport")
    def _validate_transport(self, _key: str, value: str) -> str:
        return _validate_enum_member(McpTransport, "transport", value)

    @validates("trust_state")
    def _validate_trust_state(self, _key: str, value: str) -> str:
        return _validate_enum_member(TrustState, "trust_state", value)


class ToolRegistryEntry(CommonEntityMixin, Base):
    """A registered tool exposed by an MCP server (AG-T018). Deliberately
    persists only a `schema_digest` (see `app.domain.registry.schema_hash`),
    never the raw tool schema - the schema itself belongs with the
    connector/MCP server, not this governance record."""

    __tablename__ = "tool_registry_entries"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_tool_org_name"),)

    mcp_server_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    schema_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    capability_tags: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    side_effect_class: Mapped[str] = mapped_column(String(32), nullable=False)
    risk_default: Mapped[str] = mapped_column(String(32), nullable=False)

    @validates("side_effect_class")
    def _validate_side_effect_class(self, _key: str, value: str) -> str:
        return _validate_enum_member(SideEffectClass, "side_effect_class", value)

    @validates("risk_default")
    def _validate_risk_default(self, _key: str, value: str) -> str:
        return _validate_enum_member(RiskLevel, "risk_default", value)


# Every entity type a `RegistryRelationship` edge may reference. Kept in one
# place so the graph service's existence/referential-integrity checks and any
# future import/export tooling share one definition of "a valid registry
# entity type" instead of each re-deriving it.
REGISTRY_ENTITY_TYPES = frozenset(
    {
        "ai_system",
        "model_registry_entry",
        "agent_registry_entry",
        "data_source_registry_entry",
        "memory_store_registry_entry",
        "mcp_server_registry_entry",
        "tool_registry_entry",
    }
)


class RegistryRelationship(CommonEntityMixin, Base):
    """A typed edge in the registry relationship graph (AG-T019), relating
    any two registered entities (systems, models, agents, sources, memory
    stores, MCP servers, tools). Generic `entity_type` + `entity_id` pairs
    (rather than a foreign key per possible target table) are what let one
    table relate all seven entity kinds; `app.services.graph_service`
    enforces that both ends actually exist and belong to the caller's
    organization before a row is persisted."""

    __tablename__ = "registry_relationships"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "source_entity_type",
            "source_entity_id",
            "target_entity_type",
            "target_entity_id",
            "relationship_kind",
            name="uq_registry_relationship_edge",
        ),
    )

    source_entity_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_entity_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    target_entity_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_entity_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False, index=True
    )
    relationship_kind: Mapped[str] = mapped_column(String(32), nullable=False)

    @validates("relationship_kind")
    def _validate_relationship_kind(self, _key: str, value: str) -> str:
        return _validate_enum_member(RelationshipKind, "relationship_kind", value)

    @validates("source_entity_type", "target_entity_type")
    def _validate_entity_type(self, key: str, value: str) -> str:
        if value not in REGISTRY_ENTITY_TYPES:
            allowed = ", ".join(sorted(REGISTRY_ENTITY_TYPES))
            raise IdentifierError(f"{key} {value!r} must be one of: {allowed}")
        return value


class RegistryChangeEvent(CommonEntityMixin, Base):
    """An audit record of one tracked field changing on one registry entity
    - the shared mechanism behind every registry's "change history"
    evidence (AG-T014 names it explicitly; every other registry gets it for
    free from the same `apply_tracked_changes` helper)."""

    __tablename__ = "registry_change_events"

    entity_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    field: Mapped[str] = mapped_column(String(64), nullable=False)
    old_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    new_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    changed_by: Mapped[str] = mapped_column(String(255), nullable=False)


__all__ = [
    "REGISTRY_ENTITY_TYPES",
    "AISystem",
    "AgentRegistryEntry",
    "DataSourceRegistryEntry",
    "McpServerRegistryEntry",
    "MemoryStoreRegistryEntry",
    "ModelRegistryEntry",
    "RegistryChangeEvent",
    "RegistryRelationship",
    "ToolRegistryEntry",
]
