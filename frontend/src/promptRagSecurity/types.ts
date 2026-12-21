// Prompt/RAG security domain types (AG-T045), mirroring the request/response
// schemas the backend serves from POST /api/v1/prompt-rag/inspect
// (backend/app/schemas/prompt_rag_inspection.py). Plain string unions, not
// enums - same "only ever round-trips through fetch() JSON" rationale
// registry/types.ts already documents for its own TrustState/LifecycleState.

export type TrustState = "untrusted" | "provisional" | "trusted" | "restricted" | "revoked";

export const TRUST_STATES: TrustState[] = [
  "untrusted",
  "provisional",
  "trusted",
  "restricted",
  "revoked",
];

export type TrustZone = "system" | "developer" | "user" | "retrieved" | "tool_output" | "data";

export type ConflictAction = "allow" | "redact" | "isolate" | "convert_to_data_only" | "block";

export type RiskLevel = "low" | "medium" | "high";

/** One retrieved chunk's content plus the provenance/ACL metadata the
 * caller already holds for it - the investigator fills this in by hand in
 * this UI, standing in for a real retrieval pipeline that would supply it
 * automatically (see PromptRagInspector.tsx's form). */
export interface RetrievedChunkInput {
  content: string;
  allowed_agents: string[];
  source_trust_state: TrustState;
  has_signature: boolean;
}

export interface PromptRagInspectionRequest {
  system_instructions?: string;
  developer_instructions?: string;
  user_message: string;
  attachments: string[];
  retrieved_chunks: RetrievedChunkInput[];
  requesting_agent_id?: string;
}

export interface TransformedSegment {
  zone: TrustZone;
  label: string;
  action: ConflictAction;
  included: boolean;
  content: string;
  reason_codes: string[];
}

export interface InjectionFinding {
  rule_id: string;
  ruleset_version: string;
  zone: TrustZone;
  label: string;
  severity: "low" | "medium" | "high";
  matched_snippet: string;
}

export interface ConflictResolution {
  zone: TrustZone;
  label: string;
  action: ConflictAction;
  policy_version: string;
  reason_codes: string[];
  confidence: number;
}

export interface RetrievalDecision {
  chunk_id: string;
  chunk_index: number;
  authorized: boolean;
  reason_code: string;
}

export interface ContextTrustScore {
  risk_level: RiskLevel;
  points: number;
  policy_version: string;
  reason_codes: string[];
}

export interface PromptRagInspectionResponse {
  segments: TransformedSegment[];
  findings: InjectionFinding[];
  conflict_resolutions: ConflictResolution[];
  retrieval_decisions: RetrievalDecision[];
  trust_scores: Record<string, ContextTrustScore>;
  assembled_safe_context: string;
}
