import type {
  AssuranceRunRead,
  ControlCoverageScore,
  DashboardSummary,
  ExportJobCreateRequest,
  ExportJobRead,
  FindingCreateRequest,
  FindingRead,
  IncidentRead,
  InvestigationNoteCreateRequest,
  InvestigationNoteRead,
} from "./types";

// Same same-origin `/api/v1` convention approval/api.ts, registry/api.ts,
// promptRagSecurity/api.ts and toolAuthorization/api.ts already document.
const API_BASE = "/api/v1/investigation";

export class InvestigationApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "InvestigationApiError";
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
    throw new InvestigationApiError(
      response.status,
      `${path || "/"} request failed: ${response.status} ${body}`.trim(),
    );
  }
  return (await response.json()) as TResponse;
}

// --- findings (AG-T073) -----------------------------------------------------

export async function createFinding(
  payload: FindingCreateRequest,
  token: string,
): Promise<FindingRead> {
  return request<FindingRead>("/findings", token, { method: "POST", body: JSON.stringify(payload) });
}

export async function acknowledgeFinding(findingId: string, token: string): Promise<FindingRead> {
  return request<FindingRead>(`/findings/${findingId}/acknowledge`, token, { method: "POST" });
}

export async function resolveFinding(findingId: string, token: string): Promise<FindingRead> {
  return request<FindingRead>(`/findings/${findingId}/resolve`, token, { method: "POST" });
}

export async function markFindingFalsePositive(
  findingId: string,
  token: string,
): Promise<FindingRead> {
  return request<FindingRead>(`/findings/${findingId}/false-positive`, token, { method: "POST" });
}

// --- session timeline / incidents (AG-T074, AG-T075) ------------------------

export async function fetchSessionTimeline(
  sessionId: string,
  token: string,
): Promise<FindingRead[]> {
  return request<FindingRead[]>(`/sessions/${sessionId}/timeline`, token);
}

export async function syncIncidentForSession(
  sessionId: string,
  token: string,
): Promise<IncidentRead> {
  return request<IncidentRead>(`/sessions/${sessionId}/incident/sync`, token, { method: "POST" });
}

export async function fetchIncidents(token: string): Promise<IncidentRead[]> {
  return request<IncidentRead[]>("/incidents", token);
}

// --- investigation notes (AG-T076) ------------------------------------------

export async function addInvestigationNote(
  incidentId: string,
  payload: InvestigationNoteCreateRequest,
  token: string,
): Promise<InvestigationNoteRead> {
  return request<InvestigationNoteRead>(`/incidents/${incidentId}/notes`, token, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchInvestigationNotes(
  incidentId: string,
  token: string,
): Promise<InvestigationNoteRead[]> {
  return request<InvestigationNoteRead[]>(`/incidents/${incidentId}/notes`, token);
}

// --- assurance suite / coverage (AG-T077, AG-T078) --------------------------

export async function runAssuranceSuite(token: string): Promise<AssuranceRunRead> {
  return request<AssuranceRunRead>("/assurance/run", token, { method: "POST" });
}

export async function fetchAssuranceRuns(token: string): Promise<AssuranceRunRead[]> {
  return request<AssuranceRunRead[]>("/assurance/runs", token);
}

export async function fetchCoverage(token: string): Promise<ControlCoverageScore> {
  return request<ControlCoverageScore>("/coverage", token);
}

// --- dashboard (AG-T079) -----------------------------------------------------

export async function fetchDashboardSummary(token: string): Promise<DashboardSummary> {
  return request<DashboardSummary>("/dashboard", token);
}

// --- exports (AG-T080) -------------------------------------------------------

export async function createExportJob(
  payload: ExportJobCreateRequest,
  token: string,
): Promise<ExportJobRead> {
  return request<ExportJobRead>("/exports", token, { method: "POST", body: JSON.stringify(payload) });
}

export async function processExportJob(exportJobId: string, token: string): Promise<ExportJobRead> {
  return request<ExportJobRead>(`/exports/${exportJobId}/process`, token, { method: "POST" });
}

export async function fetchExportJobs(token: string): Promise<ExportJobRead[]> {
  return request<ExportJobRead[]>("/exports", token);
}
