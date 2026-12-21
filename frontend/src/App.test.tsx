import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { jsonResponse, pageResponse, signIn, TEST_IDENTITY } from "./test-utils";

/**
 * Application-shell evidence for spec §6.1:
 *
 *   "Responsive React application with a left navigation, page header,
 *    organization/workspace context, global search, notification area and
 *    user profile menu."
 *
 * Each of those six is asserted here, plus the two rules that make the shell
 * correct rather than merely present: navigation is URL-addressable (§6.4),
 * and a link the signed-in role cannot use is not offered (§6.1's "UI
 * controls only improve presentation" - the API still enforces it).
 */

function stubApi(identity = TEST_IDENTITY) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === "string" ? input : input.toString();
    if (url.includes("/whoami")) return jsonResponse(identity);
    if (url.includes("/investigation/dashboard")) {
      return jsonResponse({
        findings_by_status: { open: 2, resolved: 1 },
        findings_by_category: { output_dlp: 2, prompt_injection: 1 },
        findings_by_severity: { high: 1, medium: 2 },
        incidents_by_status: { open: 1 },
        assurance_runs: 3,
      });
    }
    if (url.includes("/investigation/coverage")) {
      return jsonResponse({
        overall_score: 0.83,
        categories: [
          { category: "prompt_injection", score: 1, reason_codes: [] },
          { category: "mcp_trust", score: 0, reason_codes: ["coverage:not_configured"] },
        ],
      });
    }
    return jsonResponse(pageResponse([]));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("App shell", () => {
  beforeEach(() => {
    window.history.pushState({}, "", "/");
  });

  afterEach(() => {
    window.sessionStorage.clear();
    window.localStorage.clear();
    vi.unstubAllGlobals();
  });

  it("shows the sign-in screen when no session exists", async () => {
    stubApi();
    render(<App />);

    expect(
      await screen.findByRole("button", { name: /^Sign in$/ }),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Bearer token")).not.toBeInTheDocument();
  });

  it("shows an actionable error for rejected credentials", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ error: "invalid_grant" }, 400)));
    render(<App />);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Username"), "soban");
    await user.type(screen.getByLabelText("Password"), "incorrect");
    await user.click(screen.getByRole("button", {name: "Sign in"}));
    expect(await screen.findByRole("alert")).toHaveTextContent("Username or password is incorrect.");
  });

  it("renders all six required shell elements once signed in", async () => {
    signIn();
    stubApi();
    render(<App />);

    // 1. left navigation
    const nav = await screen.findByRole("navigation", { name: "Primary" });
    expect(within(nav).getByRole("link", { name: /Dashboard/ })).toBeInTheDocument();
    // 2. page header
    expect(await screen.findByRole("heading", { name: "Security overview" })).toBeInTheDocument();
    // 3. organization context
    expect(screen.getByText("Organization")).toBeInTheDocument();
    expect(screen.getByText(TEST_IDENTITY.organization_id.slice(0, 8))).toBeInTheDocument();
    // 4. global search
    expect(screen.getByLabelText("Search by identifier")).toBeInTheDocument();
    // 5. notification area
    expect(screen.getByRole("button", { name: /Notifications/ })).toBeInTheDocument();
    // 6. user profile menu
    expect(
      screen.getByRole("button", { name: /Account menu for test@example.test/ }),
    ).toBeInTheDocument();
  });

  it("offers a skip link so a keyboard user can bypass the navigation", async () => {
    signIn();
    stubApi();
    render(<App />);

    const skip = await screen.findByRole("link", { name: "Skip to main content" });
    expect(skip).toHaveAttribute("href", "#main-content");
  });

  it("navigates to a view and puts it in the URL", async () => {
    signIn();
    stubApi();
    render(<App />);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("link", { name: /Gateway decisions/ }));

    expect(await screen.findByRole("heading", { name: "Gateway decisions" })).toBeInTheDocument();
    // §6.4: a view (and later its filters) is linkable, not hidden in state.
    expect(window.location.pathname).toBe("/gateway");
  });

  it("hides navigation a role cannot use, and refuses the route directly", async () => {
    signIn();
    // An analyst holds `read` only: no approvals, no audit, no policy edit.
    stubApi({ ...TEST_IDENTITY, roles: ["analyst"] });
    render(<App />);

    await screen.findByRole("heading", { name: "Security overview" });
    const nav = screen.getByRole("navigation", { name: "Primary" });

    expect(within(nav).queryByRole("link", { name: /Audit trail/ })).not.toBeInTheDocument();
    expect(
      within(nav).queryByRole("link", { name: /Policy administration/ }),
    ).not.toBeInTheDocument();
    // Still reachable by typing the URL - and refused there too, rather than
    // rendering a blank page.
    window.history.pushState({}, "", "/audit");
    render(<App />);
    expect(
      await screen.findByText(/You do not have access to the audit trail/),
    ).toBeInTheDocument();
  });

  it("shows the profile menu's roles and signs out", async () => {
    signIn();
    stubApi();
    render(<App />);
    const user = userEvent.setup();

    await user.click(
      await screen.findByRole("button", { name: /Account menu for test@example.test/ }),
    );
    expect(screen.getByText("admin, auditor")).toBeInTheDocument();

    await user.click(screen.getByRole("menuitem", { name: "Sign out" }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /^Sign in$/ })).toBeInTheDocument();
    });
  });

  it("returns to sign-in with a reason when the token is rejected", async () => {
    signIn("expired-token");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse(
          { error: { code: "unauthenticated", message: "expired", request_id: "r", details: [] } },
          401,
        ),
      ),
    );
    render(<App />);

    expect(await screen.findByRole("alert")).toHaveTextContent(/session expired/i);
  });

  it("renders an unknown route as a not-found page instead of a blank screen", async () => {
    signIn();
    stubApi();
    window.history.pushState({}, "", "/does-not-exist");
    render(<App />);

    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});
