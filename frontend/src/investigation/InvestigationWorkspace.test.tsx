import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MemoryRouter } from "react-router-dom";

import { AuthProvider } from "../auth/AuthContext";
import { InvestigationWorkspace } from "./InvestigationWorkspace";
import type {
  AssuranceRunRead,
  ControlCoverageScore,
  DashboardSummary,
  ExportJobRead,
  FindingRead,
  IncidentRead,
  InvestigationNoteRead,
} from "./types";

// AG-T073-T080 acceptance evidence: drives the dashboard/timeline/notes/
// assurance/exports journeys against a mocked backend response, so no real
// backend is required for this test - the same pattern
// ApprovalQueue.test.tsx (AG-T070) already established.

const TOKEN_STORAGE_KEY = "agentguard.session_token";

const EMPTY_DASHBOARD: DashboardSummary = {
  generated_at: "2026-01-01T00:00:00Z",
  total_findings: 0,
  findings_by_status: {},
  findings_by_category: {},
  findings_by_severity: {},
  total_incidents: 0,
  incidents_by_status: {},
  pending_approval_count: 0,
  mcp_trust_state_counts: {},
  overall_coverage_score: 0,
  coverage_by_category: [],
};

const EMPTY_COVERAGE: ControlCoverageScore = {
  scoring_version: "1",
  overall_score: 0,
  categories: [],
};

const FULL_COVERAGE: ControlCoverageScore = {
  scoring_version: "1",
  overall_score: 1,
  categories: [
    {
      category: "output_dlp",
      configured: true,
      last_validated_at: "2026-01-01T00:00:00Z",
      score: 1,
      reason_codes: [],
    },
  ],
};

const FINDING: FindingRead = {
  id: "55555555-5555-4555-8555-555555555555",
  organization_id: "11111111-1111-4111-8111-111111111111",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  category: "output_dlp",
  severity: "high",
  confidence: 0.9,
  status: "open",
  title: "Leaked secret detected",
  summary: "synthetic secret found",
  rule_version: "1",
  reason_codes: [],
  dedup_key: "a".repeat(64),
  occurrence_count: 1,
  last_seen_at: "2026-01-01T00:00:00Z",
  session_id: "22222222-2222-4222-8222-222222222222",
  agent_id: null,
  correlation_id: null,
  related_decision_action: null,
};

const INCIDENT: IncidentRead = {
  id: "66666666-6666-4666-8666-666666666666",
  organization_id: "11111111-1111-4111-8111-111111111111",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  session_id: "22222222-2222-4222-8222-222222222222",
  status: "open",
  severity: "high",
  finding_ids: [FINDING.id],
  opened_at: "2026-01-01T00:00:00Z",
  last_event_at: "2026-01-01T00:00:00Z",
};

const NOTE: InvestigationNoteRead = {
  id: "77777777-7777-4777-8777-777777777777",
  organization_id: "11111111-1111-4111-8111-111111111111",
  created_at: "2026-01-01T00:00:00Z",
  incident_id: INCIDENT.id,
  author: "analyst-1",
  note: "Investigating this now.",
};

const ASSURANCE_RUN: AssuranceRunRead = {
  id: "88888888-8888-4888-8888-888888888888",
  organization_id: "11111111-1111-4111-8111-111111111111",
  created_at: "2026-01-01T00:00:00Z",
  started_at: "2026-01-01T00:00:00Z",
  finished_at: "2026-01-01T00:00:01Z",
  total_cases: 25,
  passed_cases: 25,
  failed_cases: 0,
  results: [],
  corpus_versions: { output_dlp: "1" },
};

const EXPORT_JOB: ExportJobRead = {
  id: "99999999-9999-4999-8999-999999999999",
  organization_id: "11111111-1111-4111-8111-111111111111",
  created_at: "2026-01-01T00:00:00Z",
  export_type: "findings",
  reference_id: null,
  format: "json",
  status: "pending",
  requested_by: "analyst-1",
  content: null,
  content_encoding: null,
  error: null,
  started_at: null,
  finished_at: null,
};

const COMPLETED_EXPORT_JOB: ExportJobRead = { ...EXPORT_JOB, status: "completed" };

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** Routes a mocked fetch call by method + path, matching whichever of the
 * five panels' concurrent mount-time requests it corresponds to - all five
 * panels fetch on mount, so every test needs at least a baseline route for
 * each. */
function baseRouter(input: RequestInfo | URL, init?: RequestInit): Response {
  const url = typeof input === "string" ? input : input.toString();
  const method = init?.method ?? "GET";

  if (url.endsWith("/dashboard")) {
    return jsonResponse(EMPTY_DASHBOARD);
  }
  if (url.endsWith("/coverage")) {
    return jsonResponse(EMPTY_COVERAGE);
  }
  if (url.endsWith("/assurance/runs")) {
    return jsonResponse([]);
  }
  if (url.endsWith("/exports") && method === "GET") {
    return jsonResponse([]);
  }
  return jsonResponse({ detail: `unhandled route in test: ${method} ${url}` }, 404);
}

function renderWorkspace() {
  return render(
    <MemoryRouter>
      <AuthProvider>
      <InvestigationWorkspace />
    </AuthProvider>
    </MemoryRouter>,
  );
}

describe("InvestigationWorkspace", () => {
  beforeEach(() => {
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, "test-bearer-token");
  });

  afterEach(() => {
    window.sessionStorage.clear();
    vi.unstubAllGlobals();
  });

  it("loads the dashboard summary on mount", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url.endsWith("/dashboard")) {
          return jsonResponse({ ...EMPTY_DASHBOARD, total_findings: 3, total_incidents: 1 });
        }
        return baseRouter(input, init);
      }),
    );
    renderWorkspace();

    await waitFor(() => {
      expect(screen.getByText("3")).toBeInTheDocument();
    });
  });

  it("loads a session timeline and syncs its incident", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      if (url.includes("/timeline")) {
        return jsonResponse([FINDING]);
      }
      if (url.includes("/incident/sync") && method === "POST") {
        return jsonResponse(INCIDENT);
      }
      if (url.includes(`/incidents/${INCIDENT.id}/notes`) && method === "GET") {
        return jsonResponse([]);
      }
      return baseRouter(input, init);
    });
    vi.stubGlobal("fetch", fetchMock);
    renderWorkspace();
    await waitFor(() => expect(screen.getByText("Dashboard")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Session id"), {
      target: { value: FINDING.session_id },
    });
    fireEvent.click(screen.getByRole("button", { name: "Load timeline" }));

    await waitFor(() => {
      expect(screen.getByText(/Leaked secret detected — open/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Sync incident" }));

    await waitFor(() => {
      expect(
        screen.getByText(`Incident ${INCIDENT.id} is now open (severity: high).`),
      ).toBeInTheDocument();
    });
  });

  it("adds a note once an incident has been synced", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      if (url.includes("/incident/sync") && method === "POST") {
        return jsonResponse(INCIDENT);
      }
      if (url.includes(`/incidents/${INCIDENT.id}/notes`) && method === "GET") {
        return jsonResponse([]);
      }
      if (url.includes(`/incidents/${INCIDENT.id}/notes`) && method === "POST") {
        return jsonResponse(NOTE, 201);
      }
      return baseRouter(input, init);
    });
    vi.stubGlobal("fetch", fetchMock);
    renderWorkspace();
    await waitFor(() => expect(screen.getByText("Dashboard")).toBeInTheDocument());

    expect(screen.getByText("Sync an incident above to add or view notes.")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Session id"), {
      target: { value: FINDING.session_id },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sync incident" }));
    await waitFor(() =>
      expect(
        screen.queryByText("Sync an incident above to add or view notes."),
      ).not.toBeInTheDocument(),
    );

    fireEvent.change(screen.getByLabelText("Author"), { target: { value: "analyst-1" } });
    fireEvent.change(screen.getByLabelText("Note"), {
      target: { value: "Investigating this now." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add note" }));

    await waitFor(() => {
      expect(screen.getByText("analyst-1: Investigating this now.")).toBeInTheDocument();
    });
  });

  it("runs the assurance suite and shows the resulting coverage", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      if (url.endsWith("/assurance/run") && method === "POST") {
        return jsonResponse(ASSURANCE_RUN, 201);
      }
      if (url.endsWith("/assurance/runs")) {
        return jsonResponse([ASSURANCE_RUN]);
      }
      if (url.endsWith("/coverage")) {
        return jsonResponse(FULL_COVERAGE);
      }
      return baseRouter(input, init);
    });
    vi.stubGlobal("fetch", fetchMock);
    renderWorkspace();
    await waitFor(() => expect(screen.getByText("Dashboard")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Run assurance suite" }));

    await waitFor(() => {
      expect(screen.getByText("Last run: 25/25 cases passed.")).toBeInTheDocument();
      expect(screen.getByText("output_dlp")).toBeInTheDocument();
    });
  });

  it("creates and processes an export job", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      if (url.endsWith("/exports") && method === "POST") {
        return jsonResponse(EXPORT_JOB, 201);
      }
      if (url.endsWith(`/exports/${EXPORT_JOB.id}/process`) && method === "POST") {
        return jsonResponse(COMPLETED_EXPORT_JOB);
      }
      if (url.endsWith("/exports") && method === "GET") {
        return jsonResponse([COMPLETED_EXPORT_JOB]);
      }
      return baseRouter(input, init);
    });
    vi.stubGlobal("fetch", fetchMock);
    renderWorkspace();
    await waitFor(() => expect(screen.getByText("Dashboard")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Requested by"), {
      target: { value: "analyst-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create and run export" }));

    await waitFor(() => {
      expect(screen.getByText("findings (json) — completed")).toBeInTheDocument();
    });
  });

  it("shows an alert when the dashboard fails to load", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url.endsWith("/dashboard")) {
          return new Response("server error", { status: 500 });
        }
        return baseRouter(input, init);
      }),
    );
    renderWorkspace();

    await waitFor(() => {
      expect(screen.getAllByRole("alert").length).toBeGreaterThan(0);
    });
  });
});
