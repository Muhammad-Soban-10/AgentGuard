import "@testing-library/jest-dom/vitest";

import { vi } from "vitest";

/**
 * Harness-level handling of the shell's identity lookup.
 *
 * `AuthProvider` fetches `/whoami` once per token to learn the signed-in
 * roles, because the frontend must never trust its own decode of an
 * unverified JWT. That is one request every component test would otherwise
 * have to stub, for a concern none of them are about.
 *
 * So the harness provides a *fallback*: any `fetch` stub a test installs is
 * wrapped, and `/whoami` is offered to the test's own mock first. Only if
 * that mock declines - by throwing, which is what these stubs do for an
 * unhandled URL - does the harness answer with a default identity.
 *
 * The fallback ordering matters: a test that wants to control identity (a
 * different role set, or a rejected token) simply handles `/whoami` itself
 * and wins. A test that does not care never has to mention it. Every other
 * call is delegated untouched, so `expect(fetchMock).toHaveBeenCalledWith`,
 * `mockImplementationOnce` and call-count assertions behave exactly as
 * written.
 */
const TEST_IDENTITY = {
  subject: "test-user",
  email: "test@example.test",
  organization_id: "11111111-1111-4111-8111-111111111111",
  roles: ["admin", "auditor"],
};

const originalStubGlobal = vi.stubGlobal.bind(vi);

vi.stubGlobal = ((name: string, value: unknown) => {
  if (name !== "fetch" || typeof value !== "function") {
    return originalStubGlobal(name, value);
  }

  const delegate = value as (
    input: RequestInfo | URL,
    init?: RequestInit,
  ) => Promise<Response>;

  const wrapped = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    if (!url.includes("/whoami")) {
      return delegate(input, init);
    }
    try {
      return await delegate(input, init);
    } catch {
      // The test's stub does not handle identity, so supply the default.
      return new Response(JSON.stringify(TEST_IDENTITY), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
  };

  // Carry the mock's own surface across so a test holding the original
  // reference can still configure and assert on it.
  Object.assign(wrapped, value);
  return originalStubGlobal(name, wrapped);
}) as typeof vi.stubGlobal;
