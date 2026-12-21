// Tool authorization / action firewall domain types (AG-T060), mirroring
// the schemas the backend serves from /api/v1/tool-authorization/*
// (backend/app/schemas/tool_authorization.py, backend/app/domain/
// tool_authorization/{enums,canonical_request,classification,
// policy_engine}.py). Plain string unions, not enums - same
// "only ever round-trips through fetch() JSON" rationale registry/types.ts
// and promptRagSecurity/types.ts already document for their own unions.

export type TargetClass =
  | "filesystem"
  | "database"
  | "external_api"
  | "communication"
  | "financial"
  | "code_execution"
  | "other";

export const TARGET_CLASSES: TargetClass[] = [
  "filesystem",
  "database",
  "external_api",
  "communication",
  "financial",
  "code_execution",
  "other",
];

export type Obligation =
  | "require_approval"
  | "redact_output"
  | "sandbox_execution"
  | "log_only"
  | "notify_owner";

export const OBLIGATIONS: Obligation[] = [
  "require_approval",
  "redact_output",
  "sandbox_execution",
  "log_only",
  "notify_owner",
];

export type PolicyAction = "allow" | "modify" | "sandbox" | "approval" | "block";

export interface ToolAuthorizationEvaluateRequest {
  correlation_id: string;
  subject: string;
  agent_id: string;
  session_id: string;
  delegation_grant_id?: string;
  tool_registry_entry_id: string;
  target: string;
  arguments: Record<string, unknown>;
  data_classes: string[];
}

export interface ToolAuthorizationRequest {
  correlation_id: string;
  subject: string;
  agent_id: string;
  session_id: string;
  delegation_grant_id: string | null;
  tool_registry_entry_id: string;
  target: string;
  arguments_digest: string;
  data_classes: string[];
}

export interface TargetClassification {
  ruleset_version: string;
  contains_sensitive_value: boolean;
  external_destination: boolean;
  impact_indicators: string[];
}

export interface PolicyDecision {
  action: PolicyAction;
  policy_version: string;
  reason_codes: string[];
}

export interface ToolAuthorizationOutcome {
  request: ToolAuthorizationRequest;
  classification: TargetClassification;
  decision: PolicyDecision;
  human_reasons: string[];
  obligations: string[];
}

export interface RiskProfileCreateRequest {
  tool_registry_entry_id: string;
  target_class: TargetClass;
  data_classes_accessed: string[];
  reversible: boolean;
  default_obligations: Obligation[];
}

export interface ToolRiskProfileRead {
  id: string;
  organization_id: string;
  created_at: string;
  updated_at: string;
  source_record_id: string | null;
  version: number;
  tool_registry_entry_id: string;
  target_class: TargetClass;
  data_classes_accessed: string[];
  reversible: boolean;
  default_obligations: string[];
}

export interface ToolChangeAlertRequest {
  tool_registry_entry_id: string;
  mcp_server_id?: string;
  schema: Record<string, unknown>;
  description?: string;
  changed_by: string;
}

export interface ToolChangeAlert {
  tool_registry_entry_id: string;
  changed: boolean;
  fingerprint: string;
  trust_downgraded: boolean;
  previous_trust_state: string | null;
  new_trust_state: string | null;
  policy_version: string | null;
}
