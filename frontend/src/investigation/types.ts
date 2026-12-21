// AI Detection/Investigation/Assurance domain types (AG-T073-T080),
// mirroring the schemas the backend serves from /api/v1/investigation/*
// (backend/app/schemas/investigation.py, backend/app/domain/investigation/
// models.py, coverage_scoring.py). Plain string unions, not enums - same
// "only ever round-trips through fetch() JSON" rationale approval/types.ts
// and the other modules already document for their own unions.

export type FindingCategory =
  | "prompt_injection"
  | "rag_integrity"
  | "tool_authorization"
  | "memory_isolation"
  | "output_dlp"
  | "mcp_trust"
  | "other";

export type FindingSeverity = "low" | "medium" | "high" | "critical";

export type FindingStatus = "open" | "acknowledged" | "resolved" | "false_positive";

export type IncidentStatus = "open" | "acknowledged" | "resolved";

export type ExportFormat = "csv" | "json" | "pdf";

export type ExportStatus = "pending" | "running" | "completed" | "failed";

export interface FindingCreateRequest {
  category: FindingCategory;
  severity: FindingSeverity;
  confidence: number;
  title: string;
  summary: string;
  rule_version: string;
  detail_digest: string;
  reason_codes?: string[];
  session_id?: string;
  agent_id?: string;
  correlation_id?: string;
  related_decision_action?: string;
}

export interface FindingRead {
  id: string;
  organization_id: string;
  created_at: string;
  updated_at: string;
  category: FindingCategory;
  severity: FindingSeverity;
  confidence: number;
  status: FindingStatus;
  title: string;
  summary: string;
  rule_version: string;
  reason_codes: string[];
  dedup_key: string;
  occurrence_count: number;
  last_seen_at: string;
  session_id: string | null;
  agent_id: string | null;
  correlation_id: string | null;
  related_decision_action: string | null;
}

export interface IncidentRead {
  id: string;
  organization_id: string;
  created_at: string;
  updated_at: string;
  session_id: string;
  status: IncidentStatus;
  severity: FindingSeverity;
  finding_ids: string[];
  opened_at: string;
  last_event_at: string;
}

export interface InvestigationNoteCreateRequest {
  author: string;
  note: string;
}

export interface InvestigationNoteRead {
  id: string;
  organization_id: string;
  created_at: string;
  incident_id: string;
  author: string;
  note: string;
}

export interface AssuranceRunRead {
  id: string;
  organization_id: string;
  created_at: string;
  started_at: string;
  finished_at: string;
  total_cases: number;
  passed_cases: number;
  failed_cases: number;
  results: Array<Record<string, unknown>>;
  corpus_versions: Record<string, string>;
}

export interface CategoryCoverage {
  category: FindingCategory;
  configured: boolean;
  last_validated_at: string | null;
  score: number;
  reason_codes: string[];
}

export interface ControlCoverageScore {
  scoring_version: string;
  overall_score: number;
  categories: CategoryCoverage[];
}

export interface CoverageCategoryCount {
  category: string;
  score: number;
}

export interface DashboardSummary {
  generated_at: string;
  total_findings: number;
  findings_by_status: Record<string, number>;
  findings_by_category: Record<string, number>;
  findings_by_severity: Record<string, number>;
  total_incidents: number;
  incidents_by_status: Record<string, number>;
  pending_approval_count: number;
  mcp_trust_state_counts: Record<string, number>;
  overall_coverage_score: number;
  coverage_by_category: CoverageCategoryCount[];
}

export interface ExportJobCreateRequest {
  export_type: string;
  format: ExportFormat;
  requested_by: string;
  reference_id?: string;
}

export interface ExportJobRead {
  id: string;
  organization_id: string;
  created_at: string;
  export_type: string;
  reference_id: string | null;
  format: ExportFormat;
  status: ExportStatus;
  requested_by: string;
  content: string | null;
  content_encoding: string | null;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
}
