import type { PromptRagInspectionRequest, PromptRagInspectionResponse } from "./types";

// Same same-origin `/api/v1` convention registry/api.ts already documents.
const API_BASE = "/api/v1/prompt-rag";

export class PromptRagApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "PromptRagApiError";
    this.status = status;
  }
}

export async function inspectPromptAndRagContext(
  request: PromptRagInspectionRequest,
  token: string,
): Promise<PromptRagInspectionResponse> {
  const response = await fetch(`${API_BASE}/inspect`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(request),
  });
  if (!response.ok) {
    const body = await response.text().catch(() => "");
    throw new PromptRagApiError(
      response.status,
      `inspection request failed: ${response.status} ${body}`.trim(),
    );
  }
  return (await response.json()) as PromptRagInspectionResponse;
}
