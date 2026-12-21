import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MemoryRouter } from "react-router-dom";

import { AuthProvider } from "../auth/AuthContext";
import { PolicyAdmin } from "./PolicyAdmin";
import type { PolicyVersionRead } from "./types";

// AG-T081 acceptance evidence: drives the import/versions/preview/test/
// activate/evaluate workflow against a mocked backend response - the same
// pattern InvestigationWorkspace.test.tsx (AG-T073-T080) already
// established, including the "publish/rollback changes what evaluate
// returns" round trip proven end to end through the UI's own actions.

const TOKEN_STORAGE_KEY = "agentguard.session_token";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function draftVersion(overrides: Partial<PolicyVersionRead> = {}): PolicyVersionRead {
  return {
    id: "55555555-5555-4555-8555-555555555555",
    organization_id: "11111111-1111-4111-8111-111111111111",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    policy_id: "demo-policy",
    version: 1,
    content: { policy_id: "demo-policy", version: 1, rules: [] },
    status: "draft",
    source: "import",
    change_summary: "initial import",
    created_by: "test-user",
    activated_at: null,
    test_summary: null,
    ...overrides,
  };
}

function renderPolicyAdmin() {
  return render(
    <MemoryRouter>
      <AuthProvider>
      <PolicyAdmin />
    </AuthProvider>
    </MemoryRouter>,
  );
}

describe("PolicyAdmin", () => {
  beforeEach(() => {
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, "test-bearer-token");
  });

  afterEach(() => {
    window.sessionStorage.clear();
    vi.unstubAllGlobals();
  });

  it("loads the version list for the default policy id on mount", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url.endsWith("/policies/demo-policy/versions")) {
          return jsonResponse([draftVersion()]);
        }
        return jsonResponse({ detail: "unhandled" }, 404);
      }),
    );

    renderPolicyAdmin();

    await waitFor(() => {
      expect(screen.getByText(/v1 — draft \(import\)/)).toBeInTheDocument();
    });
  });

  it("imports a new draft version", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      if (url.endsWith("/versions") && method === "POST") {
        return jsonResponse(draftVersion(), 201);
      }
      if (url.endsWith("/policies/demo-policy/versions")) {
        return jsonResponse([]);
      }
      return jsonResponse({ detail: "unhandled" }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    renderPolicyAdmin();
    await waitFor(() => expect(screen.getByText("No versions imported yet for this policy.")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Import as new draft" }));

    await waitFor(() => {
      expect(screen.getByText(/Imported demo-policy version 1/)).toBeInTheDocument();
    });
  });

  it("previews, dry-run tests, and publishes a selected draft version", async () => {
    const draft = draftVersion();
    const activated = draftVersion({ status: "active" });
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      if (url.endsWith("/policies/demo-policy/versions") && method === "GET") {
        return jsonResponse([draft]);
      }
      if (url.endsWith(`/versions/${draft.id}/preview`)) {
        return jsonResponse({
          added_rules: ["new-rule"],
          removed_rules: [],
          changed_rules: [],
          default_decision_changed: false,
        });
      }
      if (url.endsWith(`/versions/${draft.id}/test`) && method === "POST") {
        return jsonResponse({ total_cases: 4, passed_cases: 4, failed_cases: 0, results: [] });
      }
      if (url.endsWith("/policies/demo-policy/activate") && method === "POST") {
        return jsonResponse(activated);
      }
      return jsonResponse({ detail: "unhandled" }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    renderPolicyAdmin();
    await waitFor(() => expect(screen.getByText(/v1 — draft/)).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: /v1 — draft/ }));
    fireEvent.click(screen.getByRole("button", { name: "Preview change" }));
    await waitFor(() => expect(screen.getByText("Added rules: new-rule")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Run dry-run tests" }));
    await waitFor(() =>
      expect(screen.getByText("Dry-run: 4/4 cases passed.")).toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole("button", { name: "Publish this version" }));
    await waitFor(() => {
      expect(screen.getByText("demo-policy version 1 is now active.")).toBeInTheDocument();
    });
  });

  it("evaluates the active policy against typed facts", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      if (url.endsWith("/policies/demo-policy/versions")) {
        return jsonResponse([]);
      }
      if (url.endsWith("/policies/demo-policy/evaluate") && method === "POST") {
        return jsonResponse({ decision: "require_approval", matched_rule: "high-risk-tools" });
      }
      return jsonResponse({ detail: "unhandled" }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    renderPolicyAdmin();
    await waitFor(() => expect(screen.getByText("No versions imported yet for this policy.")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Evaluate" }));

    await waitFor(() => {
      expect(
        screen.getByText("Decision: require_approval (matched rule: high-risk-tools)"),
      ).toBeInTheDocument();
    });
  });

  it("shows an alert when importing invalid JSON content", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url.endsWith("/policies/demo-policy/versions")) {
          return jsonResponse([]);
        }
        return jsonResponse({ detail: "unhandled" }, 404);
      }),
    );
    renderPolicyAdmin();
    await waitFor(() => expect(screen.getByText("No versions imported yet for this policy.")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Policy content"), {
      target: { value: "not json" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Import as new draft" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
  });
});
