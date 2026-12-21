import type { ApprovalDecisionRequest, ApprovalRequestCreateRequest, ApprovalRequestRead } from "./types";

// Same same-origin `/api/v1` convention registry/api.ts,
// promptRagSecurity/api.ts and toolAuthorization/api.ts already document.
const API_BASE = "/api/v1/approvals";

export class ApprovalApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApprovalApiError";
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
    throw new ApprovalApiError(
      response.status,
      `${path || "/"} request failed: ${response.status} ${body}`.trim(),
    );
  }
  return (await response.json()) as TResponse;
}

export async function submitApprovalRequest(
  payload: ApprovalRequestCreateRequest,
  token: string,
): Promise<ApprovalRequestRead> {
  return request<ApprovalRequestRead>("", token, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/**
 * The queue endpoint now returns the standard §5.4 page envelope rather than
 * a bare array. This function keeps returning a plain list because the
 * approval queue is a short, action-oriented work list rather than a browsing
 * surface - but it asks for an explicit page size instead of relying on a
 * server default, so the request is honest about being bounded.
 */
export async function fetchApprovalQueue(token: string): Promise<ApprovalRequestRead[]> {
  const page = await request<{ items: ApprovalRequestRead[] }>("?limit=100", token);
  return page.items;
}

export async function fetchApprovalRequest(
  approvalRequestId: string,
  token: string,
): Promise<ApprovalRequestRead> {
  return request<ApprovalRequestRead>(`/${approvalRequestId}`, token);
}

export async function approveApprovalRequest(
  approvalRequestId: string,
  payload: ApprovalDecisionRequest,
  token: string,
): Promise<ApprovalRequestRead> {
  return request<ApprovalRequestRead>(`/${approvalRequestId}/approve`, token, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function denyApprovalRequest(
  approvalRequestId: string,
  payload: ApprovalDecisionRequest,
  token: string,
): Promise<ApprovalRequestRead> {
  return request<ApprovalRequestRead>(`/${approvalRequestId}/deny`, token, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
