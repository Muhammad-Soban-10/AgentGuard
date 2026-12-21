"""Shared vocabulary for the AI Asset/Agent Registry domain module
(AG-T012 onward, spec module 1 per ADR-0001).

One enum set shared across every registry entity (`AISystem`,
`ModelRegistryEntry`, `AgentRegistryEntry`, `DataSourceRegistryEntry`, and
`MemoryStoreRegistryEntry`/`McpServerRegistryEntry`/`ToolRegistryEntry` from
AG-T016 onward) rather than a bespoke status enum per entity, so "what does
`lifecycle_state=deprecated` mean" has one answer across the whole registry
instead of five subtly different ones.
"""

from __future__ import annotations

from enum import StrEnum


class LifecycleState(StrEnum):
    """Where an entity is in its governance lifecycle - independent of
    whether it is currently *trusted* (see `TrustState`); a revoked entity
    is always untrusted, but an active one is not automatically trusted."""

    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    REVOKED = "revoked"


class TrustState(StrEnum):
    """Whether the platform currently trusts this entity for use - the
    field the security-relevant modules (gateway, tool firewall, DLP)
    actually gate on; `LifecycleState` alone is a governance/workflow
    status, not a security decision."""

    UNTRUSTED = "untrusted"
    PROVISIONAL = "provisional"
    TRUSTED = "trusted"
    RESTRICTED = "restricted"
    REVOKED = "revoked"


class Environment(StrEnum):
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class DataClass(StrEnum):
    """Sensitivity classification for a registered data source (AG-T015)."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class AclMode(StrEnum):
    """How a registered data source's own access control is treated by
    AgentGuard (AG-T015) - whether it's re-checked, inherited as-is, or
    unenforced."""

    INHERIT = "inherit"
    EXPLICIT = "explicit"
    PUBLIC = "public"


class MemoryType(StrEnum):
    """Kind of memory a registered memory store holds (AG-T016) - governs
    what retention/compartment rules are appropriate (e.g. episodic
    conversation memory usually needs shorter retention than a semantic
    long-term store)."""

    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    PROCEDURAL = "procedural"
    SHORT_TERM = "short_term"
    VECTOR_STORE = "vector_store"


class McpTransport(StrEnum):
    """Transport an MCP server is reached over (AG-T017)."""

    STDIO = "stdio"
    HTTP = "http"
    SSE = "sse"
    WEBSOCKET = "websocket"


class SideEffectClass(StrEnum):
    """How much real-world effect invoking a registered tool can have
    (AG-T018) - the axis the tool firewall/action-approval modules gate
    on, independent of `risk_default` (a starting risk rating, not a
    security decision by itself)."""

    READ_ONLY = "read_only"
    WRITE = "write"
    DESTRUCTIVE = "destructive"
    EXTERNAL_EFFECT = "external_effect"


class RiskLevel(StrEnum):
    """Default risk rating for a registered tool (AG-T018) - a starting
    point a policy can override, not itself an enforcement decision."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class RelationshipKind(StrEnum):
    """Kind of edge in the registry relationship graph (AG-T019) - deliberately
    a small, entity-type-agnostic vocabulary (rather than one enum member per
    entity-type pair) so the graph can relate any two registered entities
    without a combinatorial blow-up of relationship kinds."""

    USES_MODEL = "uses_model"
    OWNS_AGENT = "owns_agent"
    ACCESSES_DATA_SOURCE = "accesses_data_source"
    USES_MEMORY_STORE = "uses_memory_store"
    CONNECTS_TO_MCP_SERVER = "connects_to_mcp_server"
    EXPOSES_TOOL = "exposes_tool"
    DEPENDS_ON = "depends_on"


__all__ = [
    "AclMode",
    "DataClass",
    "Environment",
    "LifecycleState",
    "McpTransport",
    "MemoryType",
    "RelationshipKind",
    "RiskLevel",
    "SideEffectClass",
    "TrustState",
]
