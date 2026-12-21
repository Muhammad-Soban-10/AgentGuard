import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { jsonResponse, pageResponse, renderWithProviders, signIn } from "../test-utils";
import { RegistryInventory } from "./RegistryInventory";
import { SEED_AGENTS, SEED_AI_SYSTEMS } from "./seedFixtures";

/**
 * AG-T022 acceptance evidence, updated for server-side listing.
 *
 * The view used to fetch every row of an entity type and filter it in the
 * browser, so these tests asserted on what the browser removed. It now sends
 * the filter to the API and renders the page it receives - the behaviour the
 * platform's own 10,000-tool scale target (§9.3) requires - so the tests
 * assert on **what was requested** as well as what was rendered. A view that
 * silently dropped a filter would now fail rather than pass by filtering
 * client-side.
 */

function stubRegistry() {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === "string" ? input : input.toString();
    const parsed = new URL(url, "http://localhost");

    // The fake server applies the filters it is given, exactly as the real
    // one does - so a filter the component fails to send shows up as
    // unfiltered output rather than being invisibly applied here.
    const source = url.includes("/agents") ? SEED_AGENTS : SEED_AI_SYSTEMS;
    const lifecycle = parsed.searchParams.get("lifecycle_state");
    const trust = parsed.searchParams.get("trust_state");
    const filtered = source.filter(
      (row) =>
        (!lifecycle || row.lifecycle_state === lifecycle) &&
        (!trust || row.trust_state === trust),
    );
    return jsonResponse(pageResponse(filtered));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function lastRequestedUrl(fetchMock: ReturnType<typeof stubRegistry>): string {
  const calls = fetchMock.mock.calls.filter(
    ([input]) => !String(input).includes("/whoami"),
  );
  return String(calls[calls.length - 1]?.[0] ?? "");
}

describe("RegistryInventory", () => {
  beforeEach(() => signIn());

  afterEach(() => {
    window.sessionStorage.clear();
    vi.unstubAllGlobals();
  });

  it("loads the default AI Systems tab and renders the page the API returned", async () => {
    const fetchMock = stubRegistry();
    renderWithProviders(<RegistryInventory />);

    await waitFor(() => {
      expect(screen.getByText("Support Copilot")).toBeInTheDocument();
    });
    expect(screen.getByText("Legacy FAQ Bot")).toBeInTheDocument();
    expect(lastRequestedUrl(fetchMock)).toContain("/api/v1/registry/ai-systems");
  });

  it("sends the lifecycle filter to the API rather than filtering in the browser", async () => {
    const fetchMock = stubRegistry();
    renderWithProviders(<RegistryInventory />);
    await waitFor(() => expect(screen.getByText("Support Copilot")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Lifecycle state"), {
      target: { value: "active" },
    });

    await waitFor(() => {
      expect(lastRequestedUrl(fetchMock)).toContain("lifecycle_state=active");
    });
    await waitFor(() => {
      expect(screen.queryByText("Legacy FAQ Bot")).not.toBeInTheDocument();
    });
    expect(screen.getByText("Support Copilot")).toBeInTheDocument();
  });

  it("sends the trust filter to the API", async () => {
    const fetchMock = stubRegistry();
    renderWithProviders(<RegistryInventory />);
    await waitFor(() => expect(screen.getByText("Support Copilot")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Trust state"), {
      target: { value: "untrusted" },
    });

    await waitFor(() => {
      expect(lastRequestedUrl(fetchMock)).toContain("trust_state=untrusted");
    });
    await waitFor(() => {
      expect(screen.getByText("Unreviewed Shadow Agent")).toBeInTheDocument();
    });
    expect(screen.queryByText("Support Copilot")).not.toBeInTheDocument();
  });

  it("flags rows with no accountable owner", async () => {
    stubRegistry();
    renderWithProviders(<RegistryInventory />);

    await waitFor(() => expect(screen.getByText("Legacy FAQ Bot")).toBeInTheDocument());

    // UC-01: "unowned components cannot receive production trust" - the gap
    // is called out per row and summarized above the table.
    expect(screen.getAllByText("ownership gap").length).toBe(2);
    expect(
      screen.getByText(/2 rows on this page has no accountable owner/),
    ).toBeInTheDocument();
  });

  it("switches entity type, requests that type, and clears the previous filters", async () => {
    const fetchMock = stubRegistry();
    renderWithProviders(<RegistryInventory />);
    await waitFor(() => expect(screen.getByText("Support Copilot")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Lifecycle state"), {
      target: { value: "active" },
    });
    await waitFor(() => expect(lastRequestedUrl(fetchMock)).toContain("lifecycle_state=active"));

    fireEvent.click(screen.getByRole("tab", { name: "Agents" }));

    await waitFor(() => {
      expect(lastRequestedUrl(fetchMock)).toContain("/api/v1/registry/agents");
    });
    // A trust/lifecycle selection from the previous type must not survive the
    // switch: it may not even exist on the new type.
    expect(lastRequestedUrl(fetchMock)).not.toContain("lifecycle_state=active");
    await waitFor(() => expect(screen.getByText("Triage Agent")).toBeInTheDocument());
  });

  it("shows the empty state when the API returns no rows", async () => {
    stubRegistry();
    renderWithProviders(<RegistryInventory />);
    await waitFor(() => expect(screen.getByText("Support Copilot")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Trust state"), {
      target: { value: "revoked" },
    });

    await waitFor(() => {
      expect(screen.getByText(/No ai systems match these filters/i)).toBeInTheDocument();
    });
  });

  it("renders the permission-denied state rather than an error when refused", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse(
          {
            error: {
              code: "permission_denied",
              message: "not permitted",
              request_id: "r",
              details: [],
            },
          },
          403,
        ),
      ),
    );
    renderWithProviders(<RegistryInventory />);

    await waitFor(() => {
      expect(
        screen.getByText(/You do not have access to the AI asset registry/),
      ).toBeInTheDocument();
    });
  });

  it("pages forward using the offset the API reported", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      const offset = Number(new URL(url, "http://localhost").searchParams.get("offset") ?? 0);
      return jsonResponse(
        pageResponse([SEED_AI_SYSTEMS[offset === 0 ? 0 : 1]], {
          total: 2,
          limit: 1,
          offset,
          next_offset: offset === 0 ? 1 : null,
        }),
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithProviders(<RegistryInventory />);
    await waitFor(() => expect(screen.getByText("Support Copilot")).toBeInTheDocument());

    const pager = screen.getByRole("navigation", { name: /pagination/i });
    fireEvent.click(within(pager).getByRole("button", { name: "Next" }));

    await waitFor(() => {
      expect(screen.getByText("Sales Draft Assistant")).toBeInTheDocument();
    });
    expect(within(pager).getByRole("button", { name: "Next" })).toBeDisabled();
  });
});
