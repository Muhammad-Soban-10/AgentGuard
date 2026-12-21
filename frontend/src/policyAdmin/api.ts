import type {
  ActivatePolicyVersionRequest,
  PolicyChangePreview,
  PolicyEvaluationRequest,
  PolicyEvaluationResult,
  PolicyTestRunSummary,
  PolicyVersionImportRequest,
  PolicyVersionRead,
} from "./types";

// Same same-origin `/api/v1` convention approval/api.ts, registry/api.ts,
// promptRagSecurity/api.ts, toolAuthorization/api.ts and investigation/api.ts
// already document.
const API_BASE = "/api/v1/policy-admin";

export class PolicyAdminApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "PolicyAdminApiError";
    this.status = status;
  }
}

async function request<TResponse>(
  path: string,
  token: string,
  init?: RequestInit,
): Promise<TResponse> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
  });
  if (!response.ok) {
    const body = await response.text().catch(() => "");
    throw new PolicyAdminApiError(
      response.status,
      `${path || "/"} request failed: ${response.status} ${body}`.trim(),
    );
  }
  return (await response.json()) as TResponse;
}

export async function importPolicyVersion(
  payload: PolicyVersionImportRequest,
  token: string,
): Promise<PolicyVersionRead> {
  return request<PolicyVersionRead>("/versions", token, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchKnownPolicyIds(token: string): Promise<string[]> {
  return request<string[]>("/policies", token);
}

export async function fetchPolicyVersions(
  policyId: string,
  token: string,
): Promise<PolicyVersionRead[]> {
  return request<PolicyVersionRead[]>(`/policies/${policyId}/versions`, token);
}

export async function fetchActivePolicyVersion(
  policyId: string,
  token: string,
): Promise<PolicyVersionRead> {
  return request<PolicyVersionRead>(`/policies/${policyId}/active`, token);
}

export async function previewPolicyVersionChange(
  versionId: string,
  token: string,
): Promise<PolicyChangePreview> {
  return request<PolicyChangePreview>(`/versions/${versionId}/preview`, token);
}

export async function runPolicyVersionTests(
  versionId: string,
  token: string,
): Promise<PolicyTestRunSummary> {
  return request<PolicyTestRunSummary>(`/versions/${versionId}/test`, token, { method: "POST" });
}

export async function activatePolicyVersion(
  policyId: string,
  payload: ActivatePolicyVersionRequest,
  token: string,
): Promise<PolicyVersionRead> {
  return request<PolicyVersionRead>(`/policies/${policyId}/activate`, token, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function evaluateActivePolicy(
  policyId: string,
  payload: PolicyEvaluationRequest,
  token: string,
): Promise<PolicyEvaluationResult> {
  return request<PolicyEvaluationResult>(`/policies/${policyId}/evaluate`, token, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
