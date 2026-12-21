// Registry domain types (AG-T022), mirroring the Read schemas the backend
// serves from /api/v1/registry/* (backend/app/schemas/registry.py). Kept as
// plain string unions (not enums) since these values only ever round-trip
// through fetch() JSON - matching the backend's StrEnum .value wire shape
// (backend/app/domain/registry/enums.py).

export type LifecycleState =
  | "draft"
  | "pending_review"
  | "approved"
  | "active"
  | "deprecated"
  | "revoked";

export const LIFECYCLE_STATES: LifecycleState[] = [
  "draft",
  "pending_review",
  "approved",
  "active",
  "deprecated",
  "revoked",
];

export type TrustState = "untrusted" | "provisional" | "trusted" | "restricted" | "revoked";

export const TRUST_STATES: TrustState[] = [
  "untrusted",
  "provisional",
  "trusted",
  "restricted",
  "revoked",
];

export type EntityTypeKey =
  | "ai_system"
  | "model_registry_entry"
  | "agent_registry_entry"
  | "data_source_registry_entry"
  | "memory_store_registry_entry"
  | "mcp_server_registry_entry"
  | "tool_registry_entry";

// A registry row is intentionally typed loosely (not a per-entity-type
// interface union) - the seven entity kinds share no common field set
// beyond `id` (see EntityTypeConfig below: e.g. ModelRegistryEntry has no
// `owner`, ToolRegistryEntry has neither `owner` nor `lifecycle_state` nor
// `trust_state`), so a generic table/filter component reads through
// `EntityTypeConfig`'s accessor functions rather than assuming any field
// beyond `id` is present.
export interface RegistryEntity {
  id: string;
  [field: string]: unknown;
}

export interface EntityTypeConfig {
  key: EntityTypeKey;
  label: string;
  /** Path segment under /api/v1/registry/ (e.g. "ai-systems"). */
  resourcePath: string;
  /** Human-readable identity for a row - not always a plain `name` field. */
  displayName: (entity: RegistryEntity) => string;
  hasOwner: boolean;
  hasLifecycleState: boolean;
  hasTrustState: boolean;
}

export const ENTITY_TYPE_CONFIGS: EntityTypeConfig[] = [
  {
    key: "ai_system",
    label: "AI Systems",
    resourcePath: "ai-systems",
    displayName: (e) => String(e.name ?? e.id),
    hasOwner: true,
    hasLifecycleState: true,
    hasTrustState: true,
  },
  {
    key: "agent_registry_entry",
    label: "Agents",
    resourcePath: "agents",
    displayName: (e) => String(e.name ?? e.id),
    hasOwner: true,
    hasLifecycleState: true,
    hasTrustState: false,
  },
  {
    key: "model_registry_entry",
    label: "Models",
    resourcePath: "models",
    displayName: (e) => `${String(e.provider ?? "?")}/${String(e.model_name ?? e.id)}`,
    hasOwner: false,
    hasLifecycleState: true,
    hasTrustState: true,
  },
  {
    key: "data_source_registry_entry",
    label: "Data Sources",
    resourcePath: "data-sources",
    displayName: (e) => String(e.name ?? e.id),
    hasOwner: true,
    hasLifecycleState: false,
    hasTrustState: true,
  },
  {
    key: "memory_store_registry_entry",
    label: "Memory Stores",
    resourcePath: "memory-stores",
    displayName: (e) => String(e.name ?? e.id),
    hasOwner: true,
    hasLifecycleState: false,
    hasTrustState: true,
  },
  {
    key: "mcp_server_registry_entry",
    label: "MCP Servers",
    resourcePath: "mcp-servers",
    displayName: (e) => String(e.name ?? e.id),
    hasOwner: true,
    hasLifecycleState: false,
    hasTrustState: true,
  },
  {
    key: "tool_registry_entry",
    label: "Tools",
    resourcePath: "tools",
    displayName: (e) => String(e.name ?? e.id),
    hasOwner: false,
    hasLifecycleState: false,
    hasTrustState: false,
  },
];

/** True if `entity.owner` is missing/blank - the "ownership gap" a
 * governance reviewer needs to see, even though the create API requires a
 * non-empty owner today: a row can still arrive with a blank/placeholder
 * owner from an import (AG-T020) or SDK registration (AG-T021) whose source
 * data never had a real one. */
export function hasOwnershipGap(entity: RegistryEntity): boolean {
  const owner = entity.owner;
  return typeof owner !== "string" || owner.trim().length === 0;
}
