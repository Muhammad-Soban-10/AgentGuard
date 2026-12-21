import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MemoryRouter } from "react-router-dom";

import { AuthProvider } from "../auth/AuthContext";
import { ToolAuthorizationInspector } from "./ToolAuthorizationInspector";
import type { ToolAuthorizationOutcome, ToolChangeAlert, ToolRiskProfileRead } from "./types";

// AG-T060 acceptance evidence: drives the full "decision viewer" journey
// (fill in a tool-call attempt -> submit -> see the resulting decision,
// classification and obligations) plus the "trust diffs" journey, both
// against a mocked backend response, so no real backend is required for
// this test - the same pattern PromptRagInspector.test.tsx (AG-T045)
// already established.

const TOKEN_STORAGE_KEY = "agentguard.session_token";

const BLOCKED_OUTCOME: ToolAuthorizationOutcome = {
  request: {
    correlation_id: "corr-1",
    subject: "user-1",
    agent_id: "11111111-1111-4111-8111-111111111111",
    session_id: "22222222-2222-4222-8222-222222222222",
    delegation_grant_id: null,
    tool_registry_entry_id: "33333333-3333-4333-8333-333333333333",
    target: "https://payments.example.test/transfer",
    arguments_digest: "a".repeat(64),
    data_classes: [],
  },
  classification: {
    ruleset_version: "1",
    contains_sensitive_value: false,
    external_destination: true,
    impact_indicators: ["financial_amount"],
  },
  decision: {
    action: "block",
    policy_version: "1",
    reason_codes: ["side_effect:external_effect", "risk:irreversible"],
  },
  human_reasons: ["This tool call has an external, irreversible side effect and is blocked."],
  obligations: [],
};

function mockFetchReturning(body: unknown, status = 200) {
  return vi.fn(
    async () =>
      new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      }),
  );
}

function renderInspector() {
  return render(
    <MemoryRouter>
      <AuthProvider>
      <ToolAuthorizationInspector />
    </AuthProvider>
    </MemoryRouter>,
  );
}

function fillEvaluateForm() {
  fireEvent.change(screen.getByLabelText("Correlation id"), {
    target: { value: "corr-1" },
  });
  fireEvent.change(screen.getByLabelText("Subject"), { target: { value: "user-1" } });
  fireEvent.change(screen.getByLabelText("Agent id"), {
    target: { value: "11111111-1111-4111-8111-111111111111" },
  });
  fireEvent.change(screen.getByLabelText("Session id"), {
    target: { value: "22222222-2222-4222-8222-222222222222" },
  });
  fireEvent.change(screen.getAllByLabelText("Tool registry entry id")[0], {
    target: { value: "33333333-3333-4333-8333-333333333333" },
  });
  fireEvent.change(screen.getByLabelText("Target"), {
    target: { value: "https://payments.example.test/transfer" },
  });
}

describe("ToolAuthorizationInspector", () => {
  beforeEach(() => {
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, "test-bearer-token");
  });

  afterEach(() => {
    window.sessionStorage.clear();
    vi.unstubAllGlobals();
  });

  it("disables the evaluate button until every required field is filled", () => {
    renderInspector();
    expect(screen.getByRole("button", { name: "Evaluate" })).toBeDisabled();

    fillEvaluateForm();

    expect(screen.getByRole("button", { name: "Evaluate" })).not.toBeDisabled();
  });

  it("runs a blocked-example evaluation end-to-end and renders the decision trace", async () => {
    vi.stubGlobal("fetch", mockFetchReturning(BLOCKED_OUTCOME));
    renderInspector();

    fillEvaluateForm();
    fireEvent.click(screen.getByRole("button", { name: "Evaluate" }));

    await waitFor(() => {
      expect(screen.getByText(/Decision: block/)).toBeInTheDocument();
    });

    expect(
      screen.getByText("This tool call has an external, irreversible side effect and is blocked."),
    ).toBeInTheDocument();
    expect(screen.getByText("No obligations attached.")).toBeInTheDocument();
    expect(screen.getByText("External destination: yes")).toBeInTheDocument();
    expect(screen.getByText(/Impact indicators: financial_amount/)).toBeInTheDocument();
  });

  it("shows an alert when the evaluate request fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("server error", { status: 500 })),
    );
    renderInspector();

    fillEvaluateForm();
    fireEvent.click(screen.getByRole("button", { name: "Evaluate" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
  });

  it("saves a risk profile and shows the confirmation", async () => {
    const savedProfile: ToolRiskProfileRead = {
      id: "44444444-4444-4444-8444-444444444444",
      organization_id: "11111111-1111-4111-8111-111111111111",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
      source_record_id: null,
      version: 1,
      tool_registry_entry_id: "33333333-3333-4333-8333-333333333333",
      target_class: "filesystem",
      data_classes_accessed: ["internal"],
      reversible: true,
      default_obligations: [],
    };
    vi.stubGlobal("fetch", mockFetchReturning(savedProfile, 201));
    renderInspector();

    fireEvent.change(screen.getAllByLabelText("Tool registry entry id")[1], {
      target: { value: "33333333-3333-4333-8333-333333333333" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save risk profile" }));

    await waitFor(() => {
      expect(
        screen.getByText(
          "Saved risk profile 44444444-4444-4444-8444-444444444444 for tool 33333333-3333-4333-8333-333333333333.",
        ),
      ).toBeInTheDocument();
    });
  });

  it("submits a trust-diff observation and shows the downgrade result", async () => {
    const alert: ToolChangeAlert = {
      tool_registry_entry_id: "33333333-3333-4333-8333-333333333333",
      changed: true,
      fingerprint: "b".repeat(64),
      trust_downgraded: true,
      previous_trust_state: "trusted",
      new_trust_state: "restricted",
      policy_version: "1",
    };
    vi.stubGlobal("fetch", mockFetchReturning(alert));
    renderInspector();

    fireEvent.change(screen.getAllByLabelText("Tool registry entry id")[2], {
      target: { value: "33333333-3333-4333-8333-333333333333" },
    });
    fireEvent.change(screen.getByLabelText("Changed by"), {
      target: { value: "user-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit observation" }));

    await waitFor(() => {
      expect(screen.getByText("Trust downgraded: yes")).toBeInTheDocument();
    });
    expect(screen.getByText("Trust state: trusted → restricted")).toBeInTheDocument();
  });
});
