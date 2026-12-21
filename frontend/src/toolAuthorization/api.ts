import type {
  RiskProfileCreateRequest,
  ToolAuthorizationEvaluateRequest,
  ToolAuthorizationOutcome,
  ToolChangeAlert,
  ToolChangeAlertRequest,
  ToolRiskProfileRead,
} from "./types";

// Same same-origin `/api/v1` convention registry/api.ts and
// promptRagSecurity/api.ts already document.
const API_BASE = "/api/v1/tool-authorization";

export class ToolAuthorizationApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ToolAuthorizationApiError";
    this.status = status;
  }
}

async function post<TResponse>(path: string, body: unknown, token: string): Promise<TResponse> {
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const responseBody = await response.text().catch(() => "");
    throw new ToolAuthorizationApiError(
      response.status,
      `${path} request failed: ${response.status} ${responseBody}`.trim(),
    );
  }
  return (await response.json()) as TResponse;
}

export async function evaluateToolAuthorization(
  request: ToolAuthorizationEvaluateRequest,
  token: string,
): Promise<ToolAuthorizationOutcome> {
  return post<ToolAuthorizationOutcome>("/evaluate", request, token);
}

export async function createToolRiskProfile(
  request: RiskProfileCreateRequest,
  token: string,
): Promise<ToolRiskProfileRead> {
  return post<ToolRiskProfileRead>("/risk-profiles", request, token);
}

export async function evaluateToolChangeAlert(
  request: ToolChangeAlertRequest,
  token: string,
): Promise<ToolChangeAlert> {
  return post<ToolChangeAlert>("/change-alert", request, token);
}
