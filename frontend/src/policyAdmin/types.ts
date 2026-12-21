// Mirrors backend/app/schemas/policy_admin.py and the pure result shapes in
// backend/app/domain/policy_admin/rule_dsl.py (AG-T081).

export type PolicyRuleDecision = "allow" | "require_approval" | "redact" | "block";
export type PolicyVersionStatus = "draft" | "active" | "archived";

export interface PolicyVersionRead {
  id: string;
  organization_id: string;
  created_at: string;
  updated_at: string;
  policy_id: string;
  version: number;
  content: Record<string, unknown>;
  status: PolicyVersionStatus;
  source: string;
  change_summary: string | null;
  created_by: string;
  activated_at: string | null;
  test_summary: PolicyTestRunSummary | null;
}

export interface PolicyVersionImportRequest {
  policy_id: string;
  content: Record<string, unknown>;
  change_summary?: string;
}

export interface ActivatePolicyVersionRequest {
  version: number;
}

export interface PolicyChangePreview {
  added_rules: string[];
  removed_rules: string[];
  changed_rules: string[];
  default_decision_changed: boolean;
}

export interface PolicyTestCaseResult {
  name: string;
  expected_decision: PolicyRuleDecision;
  actual_decision: PolicyRuleDecision;
  matched_rule: string | null;
  passed: boolean;
}

export interface PolicyTestRunSummary {
  total_cases: number;
  passed_cases: number;
  failed_cases: number;
  results: PolicyTestCaseResult[];
}

export interface PolicyEvaluationRequest {
  facts: Record<string, string>;
}

export interface PolicyEvaluationResult {
  decision: PolicyRuleDecision;
  matched_rule: string | null;
}
