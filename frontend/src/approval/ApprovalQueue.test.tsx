import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MemoryRouter } from "react-router-dom";

import { AuthProvider } from "../auth/AuthContext";
import { jsonResponse, pageResponse, TEST_IDENTITY } from "../test-utils";
import { ApprovalQueue } from "./ApprovalQueue";
import type { ApprovalRequestRead } from "./types";

// AG-T070 acceptance evidence: drives the "submit an approval-eligible
// action -> see it land in the queue -> open its change preview -> approve
// it" journey against a mocked backend response, so no real backend is
// required for this test - the same pattern
// ToolAuthorizationInspector.test.tsx (AG-T060) already established.

const TOKEN_STORAGE_KEY = "agentguard.session_token";

const QUEUED_REQUEST: ApprovalRequestRead = {
  id: "44444444-4444-4444-8444-444444444444",
  organization_id: "11111111-1111-4111-8111-111111111111",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  source_record_id: null,
  version: 1,
  tool_registry_entry_id: "33333333-3333-4333-8333-333333333333",
  correlation_id: "corr-1",
  target: "/workspace/purge",
  arguments_digest: "a".repeat(64),
  requested_by: "agent-runner",
  status: "pending",
  risk_summary: { action: "approval", reason_codes: ["reversibility:non_reversible"] },
  resolved_by: null,
  resolved_at: null,
};

const APPROVED_REQUEST: ApprovalRequestRead = {
  ...QUEUED_REQUEST,
  status: "approved",
  resolved_by: "approver-1",
  resolved_at: "2026-01-01T01:00:00Z",
};

/**
 * A fetch stub that dispatches on URL rather than on call order. The shell
 * now looks up `/whoami`, so an order-dependent chain of
 * `mockResolvedValueOnce` would break on an unrelated request - and would
 * pass for the wrong reason if the component reordered its own calls.
 */
function stubApi(options: {
  queue?: ApprovalRequestRead[];
  onPost?: (url: string) => Response;
  queueStatus?: number;
}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();
    if (url.includes("/whoami")) return jsonResponse(TEST_IDENTITY);
    if (method === "POST" && options.onPost) return options.onPost(url);
    if (url.includes("/approvals")) {
      if (options.queueStatus && options.queueStatus >= 400) {
        return new Response("server error", { status: options.queueStatus });
      }
      return jsonResponse(pageResponse(options.queue ?? []));
    }
    throw new Error(`Unhandled request in test: ${method} ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderQueue() {
  return render(
    <MemoryRouter>
      <AuthProvider>
      <ApprovalQueue />
    </AuthProvider>
    </MemoryRouter>,
  );
}

function fillSubmitForm() {
  fireEvent.change(screen.getByLabelText("Correlation id"), { target: { value: "corr-1" } });
  fireEvent.change(screen.getByLabelText("Subject"), { target: { value: "user-1" } });
  fireEvent.change(screen.getByLabelText("Agent id"), {
    target: { value: "11111111-1111-4111-8111-111111111111" },
  });
  fireEvent.change(screen.getByLabelText("Session id"), {
    target: { value: "22222222-2222-4222-8222-222222222222" },
  });
  fireEvent.change(screen.getByLabelText("Tool registry entry id"), {
    target: { value: "33333333-3333-4333-8333-333333333333" },
  });
  fireEvent.change(screen.getByLabelText("Target"), { target: { value: "/workspace/purge" } });
  fireEvent.change(screen.getByLabelText("Requested by"), { target: { value: "agent-runner" } });
}

describe("ApprovalQueue", () => {
  beforeEach(() => {
    window.sessionStorage.setItem(TOKEN_STORAGE_KEY, "test-bearer-token");
  });

  afterEach(() => {
    window.sessionStorage.clear();
    vi.unstubAllGlobals();
  });

  it("loads the pending queue on mount", async () => {
    stubApi({ queue: [QUEUED_REQUEST] });
    renderQueue();

    await waitFor(() => {
      expect(screen.getByText(/\/workspace\/purge — requested by agent-runner/)).toBeInTheDocument();
    });
  });

  it("disables the submit button until every required field is filled", async () => {
    stubApi({ queue: [] });
    renderQueue();

    expect(screen.getByRole("button", { name: "Submit for approval" })).toBeDisabled();

    fillSubmitForm();

    expect(screen.getByRole("button", { name: "Submit for approval" })).not.toBeDisabled();
  });

  it("submits an approval-eligible action and shows the queued confirmation", async () => {
    const fetchMock = stubApi({
      queue: [],
      onPost: () => jsonResponse(QUEUED_REQUEST, 201),
    });
    renderQueue();
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());

    fillSubmitForm();
    fireEvent.click(screen.getByRole("button", { name: "Submit for approval" }));

    await waitFor(() => {
      expect(
        screen.getByText("Queued approval request 44444444-4444-4444-8444-444444444444 (status: pending)."),
      ).toBeInTheDocument();
    });
  });

  it("opens a change preview and approves the selected request", async () => {
    let queue = [QUEUED_REQUEST];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.includes("/whoami")) return jsonResponse(TEST_IDENTITY);
      if (method === "POST" && url.includes("/approve")) {
        // Approving removes the request from the pending queue, which the
        // next queue read must reflect.
        queue = [];
        return jsonResponse(APPROVED_REQUEST);
      }
      return jsonResponse(pageResponse(queue));
    });
    vi.stubGlobal("fetch", fetchMock);
    renderQueue();

    await waitFor(() => {
      expect(screen.getByText(/\/workspace\/purge — requested by agent-runner/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText(/\/workspace\/purge — requested by agent-runner/));

    expect(screen.getByText("Arguments digest: " + "a".repeat(64))).toBeInTheDocument();
    expect(
      screen.getByText("Risk reason codes: reversibility:non_reversible"),
    ).toBeInTheDocument();

    expect(screen.getByRole("button", { name: "Approve" })).not.toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));

    await waitFor(() => {
      expect(
        screen.getByText(
          "Request 44444444-4444-4444-8444-444444444444 approved by approver-1.",
        ),
      ).toBeInTheDocument();
    });
    expect(screen.getByText("No pending approval requests.")).toBeInTheDocument();
  });

  it("shows an alert when loading the queue fails", async () => {
    stubApi({ queueStatus: 500 });
    renderQueue();

    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
  });
});
