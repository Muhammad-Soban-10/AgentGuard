/**
 * Shared test helpers.
 *
 * Two things every component test now needs, and one deliberate change of
 * approach:
 *
 * - Components live inside a router and read identity from `AuthProvider`,
 *   so `renderWithProviders` supplies both.
 * - `AuthProvider` fetches `/whoami` on mount to learn the signed-in roles.
 *
 * **Mocks match on URL, not on call order.** The previous tests chained
 * `mockResolvedValueOnce`, which silently couples a test to the exact number
 * and sequence of requests a component happens to make - so adding one
 * unrelated request (the identity lookup) breaks every test at once, and a
 * component that fires its requests in a different order passes for the
 * wrong reason. `mockApi` answers by route instead, which is both more
 * robust and a more faithful stand-in for a real backend.
 */

import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

import { AuthProvider } from "./auth/AuthContext";

export const TOKEN_STORAGE_KEY = "agentguard.session_token";
export const TEST_ORGANIZATION_ID = "11111111-1111-4111-8111-111111111111";

export const TEST_IDENTITY = {
  subject: "test-user",
  email: "test@example.test",
  organization_id: TEST_ORGANIZATION_ID,
  roles: ["admin", "auditor"],
};

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** The §5.5 error envelope, so tests exercise the real error shape. */
export function errorResponse(status: number, code: string, message: string): Response {
  return jsonResponse(
    { error: { code, message, request_id: "test-request-id", details: [] } },
    status,
  );
}

/** Wraps a paginated payload in the §5.4 page envelope. */
export function pageResponse<T>(items: T[], overrides: Partial<Record<string, unknown>> = {}) {
  return {
    items,
    total: items.length,
    limit: 25,
    offset: 0,
    next_offset: null,
    ...overrides,
  };
}

export interface RouteHandler {
  /** Substring matched against the request URL. */
  match: string;
  method?: string;
  respond: (url: string, init?: RequestInit) => Response | Promise<Response>;
}

/**
 * Installs a `fetch` stub that dispatches on URL. `/whoami` is answered
 * automatically unless a handler overrides it, so no test has to know that
 * the shell looks up its own identity.
 */
export function mockApi(handlers: RouteHandler[]) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();

    for (const handler of handlers) {
      if (!url.includes(handler.match)) continue;
      if (handler.method && handler.method.toUpperCase() !== method) continue;
      return handler.respond(url, init);
    }

    if (url.includes("/whoami")) {
      return jsonResponse(TEST_IDENTITY);
    }

    throw new Error(`Unhandled request in test: ${method} ${url}`);
  });

  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

export function signIn(token = "test-bearer-token"): void {
  window.sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
}

export function renderWithProviders(
  ui: ReactElement,
  { route = "/" }: { route?: string } = {},
) {
  return render(
    <MemoryRouter initialEntries={[route]}>
      <AuthProvider>{ui}</AuthProvider>
    </MemoryRouter>,
  );
}
