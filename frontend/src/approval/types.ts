// Approval queue / change preview domain types (AG-T070), mirroring the
// schemas the backend serves from /api/v1/approvals/*
// (backend/app/schemas/approval.py, backend/app/domain/approval/models.py).
// Plain string unions, not enums - same "only ever round-trips through
// fetch() JSON" rationale registry/types.ts, promptRagSecurity/types.ts and
// toolAuthorization/types.ts already document for their own unions.

export type ApprovalStatus = "pending" | "approved" | "denied";

export interface ApprovalRequestCreateRequest {
  correlation_id: string;
  subject: string;
  agent_id: string;
  session_id: string;
  delegation_grant_id?: string;
  tool_registry_entry_id: string;
  target: string;
  arguments: Record<string, unknown>;
  data_classes: string[];
  requested_by: string;
}

export interface ApprovalDecisionRequest {
  approver: string;
}

export interface ApprovalRequestRead {
  id: string;
  organization_id: string;
  created_at: string;
  updated_at: string;
  source_record_id: string | null;
  version: number;
  tool_registry_entry_id: string;
  correlation_id: string;
  target: string;
  arguments_digest: string;
  requested_by: string;
  status: ApprovalStatus;
  risk_summary: Record<string, unknown>;
  resolved_by: string | null;
  resolved_at: string | null;
}
