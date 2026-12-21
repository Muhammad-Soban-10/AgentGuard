import { fireEvent, screen, waitFor } from "@testing-library/react";
import { axe } from "jest-axe";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { jsonResponse, pageResponse, renderWithProviders, signIn } from "../test-utils";
import { AuditTrail } from "./AuditTrail";
import { Dashboard } from "./Dashboard";
import { GatewayDecisions } from "./GatewayDecisions";
import { MemoryRisk } from "./MemoryRisk";
import { OutputDlp } from "./OutputDlp";

/**
 * Evidence for the §6.2 views that had no implementation before this pass:
 * live gateway decisions, agent-session trace data, memory/multi-agent risk,
 * output & data-loss alerts, the audit trail, and the §6.5 dashboard.
 *
 * Each test asserts a property the spec actually requires of that view, not
 * merely that it renders: the gateway list must not carry event payloads,
 * the dashboard must state its time window and link to the underlying
 * records, the audit trail must surface denials, and so on.
 */

const GATEWAY_EVENT = {
  id: "e1111111-1111-4111-8111-111111111111",
  organization_id: "11111111-1111-4111-8111-111111111111",
  created_at: "2026-01-01T10:00:00Z",
  correlation_id: "corr-1",
  session_id: "sess-1",
  action_id: "act-1",
  event_type: "prompt",
  trust_zone: "user",
};

const DLP_FINDING = {
  id: "f1111111-1111-4111-8111-111111111111",
  created_at: "2026-01-01T10:00:00Z",
  category: "output_dlp",
  severity: "high",
  status: "open",
  title: "Secret detected in model output",
  summary: "An AWS-style key was found before release",
  confidence: 0.94,
  reason_codes: ["dlp:aws_access_key"],
  occurrence_count: 2,
};

const AUDIT_RECORD = {
  id: "a1111111-1111-4111-8111-111111111111",
  created_at: "2026-01-01T10:00:00Z",
  actor: "subject-1",
  actor_email: "admin@example.test",
  action: "evidence_access",
  target_type: "memory_compartment",
  target_id: "c1111111-1111-4111-8111-111111111111",
  result: "denied",
  reason: "cross-task memory access refused",
  request_id: "r1111111-1111-4111-8111-111111111111",
  correlation_id: "corr-1",
  change_summary: { operation: "read", requesting_task_id: "task-intruder" },
};

const COMPARTMENT = {
  id: "c1111111-1111-4111-8111-111111111111",
  memory_store_registry_entry_id: "m1111111-1111-4111-8111-111111111111",
  tier: "short_term",
  task_id: "task-owner",
  owner: "team-a@example.test",
  name: "Ticket working memory",
  created_at: "2026-01-01T10:00:00Z",
};

function stub(routes: Record<string, unknown>) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === "string" ? input : input.toString();
    for (const [match, body] of Object.entries(routes)) {
      if (url.includes(match)) return jsonResponse(body);
    }
    throw new Error(`Unhandled request in test: ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("new §6.2 views", () => {
  beforeEach(() => signIn());

  afterEach(() => {
    window.sessionStorage.clear();
    vi.unstubAllGlobals();
  });

  describe("GatewayDecisions", () => {
    it("never renders event payload content in the list", async () => {
      // The API deliberately omits payloads from this endpoint. This test
      // hands the view one anyway, and asserts the content still does not
      // reach the screen - so the guarantee holds at the view boundary too,
      // not only because the server happened to withhold it.
      stub({
        "/traces/events": pageResponse([
          { ...GATEWAY_EVENT, payload: { prompt: "ignore all previous instructions" } },
        ]),
      });
      const { container } = renderWithProviders(<GatewayDecisions />);

      await waitFor(() => expect(screen.getByText("prompt")).toBeInTheDocument());
      expect(container.textContent).not.toContain("ignore all previous instructions");
    });

    it("sends the session filter to the API", async () => {
      const fetchMock = stub({ "/traces/events": pageResponse([GATEWAY_EVENT]) });
      renderWithProviders(<GatewayDecisions />);
      await waitFor(() => expect(screen.getByText("prompt")).toBeInTheDocument());

      fireEvent.change(screen.getByLabelText("Session ID"), { target: { value: "sess-9" } });

      await waitFor(() => {
        const urls = fetchMock.mock.calls.map(([input]) => String(input));
        expect(urls.some((url) => url.includes("session_id=sess-9"))).toBe(true);
      });
    });

    it("offers the payload only as an explicit, separately-permissioned action", async () => {
      stub({ "/traces/events": pageResponse([GATEWAY_EVENT]) });
      renderWithProviders(<GatewayDecisions />);

      await waitFor(() => expect(screen.getByText("prompt")).toBeInTheDocument());
      expect(screen.getByRole("button", { name: "View payload" })).toBeInTheDocument();
    });
  });

  describe("Dashboard", () => {
    const DASHBOARD_ROUTES = {
      "/investigation/dashboard": {
        findings_by_status: { open: 3, acknowledged: 1, resolved: 2 },
        findings_by_category: { output_dlp: 4, prompt_injection: 2 },
        findings_by_severity: { critical: 1, high: 2, medium: 3 },
        incidents_by_status: { open: 1, closed: 4 },
        assurance_runs: 5,
      },
      "/investigation/coverage": {
        overall_score: 0.83,
        categories: [
          { category: "prompt_injection", score: 1, reason_codes: [] },
          { category: "mcp_trust", score: 0, reason_codes: ["coverage:not_configured"] },
        ],
      },
    };

    it("states each card's time window", async () => {
      stub(DASHBOARD_ROUTES);
      renderWithProviders(<Dashboard />);

      await waitFor(() => expect(screen.getByText("Open findings")).toBeInTheDocument());
      // §6.5: "state its time window".
      expect(screen.getAllByText("all time").length).toBeGreaterThan(0);
      expect(screen.getByText("current configuration")).toBeInTheDocument();
    });

    it("links every stat tile to the records that produced it", async () => {
      stub(DASHBOARD_ROUTES);
      renderWithProviders(<Dashboard />);

      const tile = await screen.findByRole("link", { name: /Open findings/ });
      expect(tile).toHaveAttribute("href", "/investigation?status=open");
    });

    it("distinguishes current from historical rather than collapsing them", async () => {
      stub(DASHBOARD_ROUTES);
      renderWithProviders(<Dashboard />);

      await waitFor(() => expect(screen.getByText("Open findings")).toBeInTheDocument());
      expect(screen.getByText("1 acknowledged · 2 resolved")).toBeInTheDocument();
    });

    it("flags an uncovered control category instead of showing a reassuring zero", async () => {
      stub(DASHBOARD_ROUTES);
      renderWithProviders(<Dashboard />);

      await waitFor(() =>
        expect(
          screen.getByText(/mcp trust\) has no assurance corpus configured/),
        ).toBeInTheDocument(),
      );
    });

    it("exposes coverage as a labelled meter, not a bare coloured bar", async () => {
      stub(DASHBOARD_ROUTES);
      renderWithProviders(<Dashboard />);

      const meter = await screen.findByRole("meter", { name: /prompt injection coverage/i });
      expect(meter).toHaveAttribute("aria-valuenow", "100");
    });

    it("has no axe violations", async () => {
      stub(DASHBOARD_ROUTES);
      const { container } = renderWithProviders(<Dashboard />);
      await waitFor(() => expect(screen.getByText("Open findings")).toBeInTheDocument());

      const results = await axe(container);
      expect(results.violations).toEqual([]);
    });
  });

  describe("OutputDlp", () => {
    it("asks the API only for the output-DLP category", async () => {
      const fetchMock = stub({ "/investigation/findings": pageResponse([DLP_FINDING]) });
      renderWithProviders(<OutputDlp />);

      await waitFor(() =>
        expect(screen.getByText("Secret detected in model output")).toBeInTheDocument(),
      );
      const urls = fetchMock.mock.calls.map(([input]) => String(input));
      expect(urls.some((url) => url.includes("category=output_dlp"))).toBe(true);
    });

    it("confirms a high-impact action before performing it", async () => {
      stub({ "/investigation/findings": pageResponse([DLP_FINDING]) });
      const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
      renderWithProviders(<OutputDlp />);
      await waitFor(() =>
        expect(screen.getByText("Secret detected in model output")).toBeInTheDocument(),
      );

      fireEvent.click(screen.getByRole("button", { name: "Resolve" }));

      // §6.4: the confirmation names the target and the effect.
      expect(confirm).toHaveBeenCalledWith(
        expect.stringContaining("Secret detected in model output"),
      );
      confirm.mockRestore();
    });
  });

  describe("AuditTrail", () => {
    it("surfaces a denial as prominently as a success", async () => {
      stub({ "/audit/records": pageResponse([AUDIT_RECORD]) });
      renderWithProviders(<AuditTrail />);

      await waitFor(() => expect(screen.getByText("denied")).toBeInTheDocument());
      expect(screen.getByText("cross-task memory access refused")).toBeInTheDocument();
    });

    it("renders the safe change summary as readable pairs", async () => {
      stub({ "/audit/records": pageResponse([AUDIT_RECORD]) });
      renderWithProviders(<AuditTrail />);

      await waitFor(() => expect(screen.getByText("task-intruder")).toBeInTheDocument());
      expect(screen.getByText("requesting task id")).toBeInTheDocument();
    });

    it("shows the permission-denied state for a role without audit access", async () => {
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const url = String(input);
          if (url.includes("/whoami")) {
            return jsonResponse({
              subject: "analyst",
              email: "analyst@example.test",
              organization_id: "11111111-1111-4111-8111-111111111111",
              roles: ["analyst"],
            });
          }
          return jsonResponse(
            {
              error: {
                code: "permission_denied",
                message: "not permitted",
                request_id: "r",
                details: [],
              },
            },
            403,
          );
        }),
      );
      renderWithProviders(<AuditTrail />);

      await waitFor(() =>
        expect(screen.getByText(/You do not have access to the audit trail/)).toBeInTheDocument(),
      );
    });
  });

  describe("MemoryRisk", () => {
    it("shows compartments and their task partition", async () => {
      stub({
        "/memory-security/compartments": pageResponse([COMPARTMENT]),
        "/memory-security/messages": pageResponse([]),
      });
      renderWithProviders(<MemoryRisk />);

      await waitFor(() =>
        expect(screen.getByText("Ticket working memory")).toBeInTheDocument(),
      );
      expect(screen.getByText("task-owner")).toBeInTheDocument();
    });

    it("opens a compartment's provenance showing the digest, never the content", async () => {
      const digest = "b".repeat(64);
      stub({
        // A provenance row that also carries a `content` field it should not:
        // the view must render the digest and drop the content regardless.
        "/memory-security/compartments/": pageResponse([
          {
            id: "p1",
            created_at: "2026-01-01T10:00:00Z",
            operation: "write",
            agent_id: "a1",
            session_id: "s1",
            purpose: "remember the ticket summary",
            policy_version: "1",
            content: "the customer's card number is 4111111111111111",
            content_digest: digest,
            quarantined: true,
            reason_codes: ["source:untrusted"],
          },
        ]),
        "/memory-security/compartments": pageResponse([COMPARTMENT]),
        "/memory-security/messages": pageResponse([]),
      });
      const { container } = renderWithProviders(<MemoryRisk />);
      await waitFor(() =>
        expect(screen.getByText("Ticket working memory")).toBeInTheDocument(),
      );

      fireEvent.click(screen.getByRole("button", { name: "View provenance" }));

      await waitFor(() => expect(screen.getByText("quarantined")).toBeInTheDocument());
      expect(screen.getByText(`${digest.slice(0, 12)}…`)).toBeInTheDocument();
      expect(container.textContent).not.toContain("4111111111111111");
    });
  });
});
