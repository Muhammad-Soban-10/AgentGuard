"""Registry API schemas (AG-T012-T019).

One Create/Update/Read schema trio per entity rather than one generic
parametrized schema: a generic schema would produce a single undifferentiated
shape in the OpenAPI docs (AG-T012's "API" evidence implies a usable API,
not just an internal contract), whereas named schemas per resource are what
`/api/docs` needs to describe each registry meaningfully. `Update` schemas
make every field optional (`exclude_unset` at the router) so a PATCH only
touches what the caller actually sent.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.identifiers import IdentifierError, validate_version_label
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
from app.domain.registry.models import REGISTRY_ENTITY_TYPES
from app.domain.registry.schema_hash import hash_tool_schema


class _ReadBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    source_record_id: str | None
    version: int


# --- AI systems --------------------------------------------------------------


class AISystemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    purpose: str = Field(min_length=1)
    environment: Environment
    owner: str = Field(min_length=1, max_length=255)
    approved_use: str | None = None
    lifecycle_state: LifecycleState = LifecycleState.DRAFT
    trust_state: TrustState = TrustState.UNTRUSTED


class AISystemUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    purpose: str | None = Field(default=None, min_length=1)
    environment: Environment | None = None
    owner: str | None = Field(default=None, min_length=1, max_length=255)
    approved_use: str | None = None
    lifecycle_state: LifecycleState | None = None
    trust_state: TrustState | None = None


class AISystemRead(_ReadBase):
    name: str
    purpose: str
    environment: Environment
    owner: str
    approved_use: str | None
    lifecycle_state: LifecycleState
    trust_state: TrustState


# --- Model registry ------------------------------------------------------------


class ModelRegistryEntryCreate(BaseModel):
    ai_system_id: uuid.UUID | None = None
    provider: str = Field(min_length=1, max_length=255)
    model_name: str = Field(min_length=1, max_length=255)
    version_label: str
    lifecycle_state: LifecycleState = LifecycleState.DRAFT
    trust_state: TrustState = TrustState.UNTRUSTED

    @field_validator("version_label")
    @classmethod
    def _validate_version_label(cls, value: str) -> str:
        try:
            return validate_version_label(value)
        except IdentifierError as exc:
            raise ValueError(str(exc)) from exc


class ModelRegistryEntryUpdate(BaseModel):
    ai_system_id: uuid.UUID | None = None
    lifecycle_state: LifecycleState | None = None
    trust_state: TrustState | None = None


class ModelRegistryEntryRead(_ReadBase):
    ai_system_id: uuid.UUID | None
    provider: str
    model_name: str
    version_label: str
    lifecycle_state: LifecycleState
    trust_state: TrustState


# --- Agent registry --------------------------------------------------------


class AgentRegistryEntryCreate(BaseModel):
    ai_system_id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=255)
    framework: str = Field(min_length=1, max_length=255)
    owner: str = Field(min_length=1, max_length=255)
    purpose: str = Field(min_length=1)
    environment: Environment
    lifecycle_state: LifecycleState = LifecycleState.DRAFT


class AgentRegistryEntryUpdate(BaseModel):
    ai_system_id: uuid.UUID | None = None
    owner: str | None = Field(default=None, min_length=1, max_length=255)
    purpose: str | None = Field(default=None, min_length=1)
    environment: Environment | None = None
    lifecycle_state: LifecycleState | None = None


class AgentRegistryEntryRead(_ReadBase):
    ai_system_id: uuid.UUID | None
    name: str
    framework: str
    owner: str
    purpose: str
    environment: Environment
    lifecycle_state: LifecycleState


class RegistryChangeEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID
    field: str
    old_value: str | None
    new_value: str | None
    changed_by: str
    created_at: datetime


# --- Data source registry ---------------------------------------------------


class DataSourceRegistryEntryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    data_class: DataClass
    acl_mode: AclMode
    owner: str = Field(min_length=1, max_length=255)
    trust_state: TrustState = TrustState.UNTRUSTED


class DataSourceRegistryEntryUpdate(BaseModel):
    data_class: DataClass | None = None
    acl_mode: AclMode | None = None
    owner: str | None = Field(default=None, min_length=1, max_length=255)
    trust_state: TrustState | None = None


class DataSourceRegistryEntryRead(_ReadBase):
    name: str
    data_class: DataClass
    acl_mode: AclMode
    owner: str
    trust_state: TrustState


# --- Memory store registry (AG-T016) ----------------------------------------


class MemoryStoreRegistryEntryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    memory_type: MemoryType
    retention_days: int | None = Field(default=None, gt=0)
    compartment: str = Field(min_length=1, max_length=255)
    owner: str = Field(min_length=1, max_length=255)
    trust_state: TrustState = TrustState.UNTRUSTED


class MemoryStoreRegistryEntryUpdate(BaseModel):
    retention_days: int | None = Field(default=None, gt=0)
    compartment: str | None = Field(default=None, min_length=1, max_length=255)
    owner: str | None = Field(default=None, min_length=1, max_length=255)
    trust_state: TrustState | None = None


class MemoryStoreRegistryEntryRead(_ReadBase):
    name: str
    memory_type: MemoryType
    retention_days: int | None
    compartment: str
    owner: str
    trust_state: TrustState


# --- MCP server registry (AG-T017) -------------------------------------------


class McpServerRegistryEntryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    endpoint_reference: str = Field(min_length=1, max_length=2048)
    transport: McpTransport
    owner: str = Field(min_length=1, max_length=255)
    trust_state: TrustState = TrustState.UNTRUSTED


class McpServerRegistryEntryUpdate(BaseModel):
    endpoint_reference: str | None = Field(default=None, min_length=1, max_length=2048)
    owner: str | None = Field(default=None, min_length=1, max_length=255)
    trust_state: TrustState | None = None


class McpServerRegistryEntryRead(_ReadBase):
    name: str
    endpoint_reference: str
    transport: McpTransport
    owner: str
    trust_state: TrustState


# --- Tool registry (AG-T018) --------------------------------------------------


class ToolRegistryEntryCreate(BaseModel):
    mcp_server_id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=255)
    tool_schema: dict[str, object] = Field(
        description="The tool's raw JSON schema, hashed into schema_digest at "
        "creation time; the schema itself is not persisted (AG-T018)."
    )
    capability_tags: list[str] = Field(default_factory=list)
    side_effect_class: SideEffectClass
    risk_default: RiskLevel = RiskLevel.LOW

    def to_model_kwargs(self) -> dict[str, object]:
        """Convert to ORM constructor kwargs: `tool_schema` never persists,
        only its `hash_tool_schema` digest does (AG-T018's "persist ...
        schema digest", not the schema)."""
        return {
            "mcp_server_id": self.mcp_server_id,
            "name": self.name,
            "schema_digest": hash_tool_schema(self.tool_schema),
            "capability_tags": self.capability_tags,
            "side_effect_class": self.side_effect_class.value,
            "risk_default": self.risk_default.value,
        }


class ToolRegistryEntryUpdate(BaseModel):
    mcp_server_id: uuid.UUID | None = None
    capability_tags: list[str] | None = None
    side_effect_class: SideEffectClass | None = None
    risk_default: RiskLevel | None = None


class ToolRegistryEntryRead(_ReadBase):
    mcp_server_id: uuid.UUID | None
    name: str
    schema_digest: str
    capability_tags: list[str]
    side_effect_class: SideEffectClass
    risk_default: RiskLevel


# --- Relationship graph (AG-T019) --------------------------------------------


def _validate_entity_type(value: str) -> str:
    if value not in REGISTRY_ENTITY_TYPES:
        allowed = ", ".join(sorted(REGISTRY_ENTITY_TYPES))
        raise ValueError(f"entity type {value!r} must be one of: {allowed}")
    return value


class RegistryRelationshipCreate(BaseModel):
    source_entity_type: str
    source_entity_id: uuid.UUID
    target_entity_type: str
    target_entity_id: uuid.UUID
    relationship_kind: RelationshipKind

    @field_validator("source_entity_type", "target_entity_type")
    @classmethod
    def _check_entity_type(cls, value: str) -> str:
        return _validate_entity_type(value)


class RegistryRelationshipRead(_ReadBase):
    source_entity_type: str
    source_entity_id: uuid.UUID
    target_entity_type: str
    target_entity_id: uuid.UUID
    relationship_kind: RelationshipKind


__all__ = [
    "AISystemCreate",
    "AISystemRead",
    "AISystemUpdate",
    "AgentRegistryEntryCreate",
    "AgentRegistryEntryRead",
    "AgentRegistryEntryUpdate",
    "DataSourceRegistryEntryCreate",
    "DataSourceRegistryEntryRead",
    "DataSourceRegistryEntryUpdate",
    "McpServerRegistryEntryCreate",
    "McpServerRegistryEntryRead",
    "McpServerRegistryEntryUpdate",
    "MemoryStoreRegistryEntryCreate",
    "MemoryStoreRegistryEntryRead",
    "MemoryStoreRegistryEntryUpdate",
    "ModelRegistryEntryCreate",
    "ModelRegistryEntryRead",
    "ModelRegistryEntryUpdate",
    "RegistryChangeEventRead",
    "RegistryRelationshipCreate",
    "RegistryRelationshipRead",
    "ToolRegistryEntryCreate",
    "ToolRegistryEntryRead",
    "ToolRegistryEntryUpdate",
]
