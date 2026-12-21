/**
 * Shared Playwright fixtures: a stubbed AgentGuard API and a signed-in page.
 *
 * The API is intercepted at the network layer rather than mocked in the
 * bundle, so the browser runs exactly the production JavaScript a deployment
 * ships. Each route can be overridden per test, which is how the
 * error/empty/permission-denied states are provoked.
 */

import { test as base, expect, type Page, type Route } from "@playwright/test";

export const ORGANIZATION_ID = "11111111-1111-4111-8111-111111111111";

export const ADMIN_IDENTITY = {
  subject: "demo-admin",
  email: "admin@example.test",
  organization_id: ORGANIZATION_ID,
  roles: ["admin", "auditor"],
};

export const ANALYST_IDENTITY = {
  subject: "demo-analyst",
  email: "analyst@example.test",
  organization_id: ORGANIZATION_ID,
  roles: ["analyst"],
};

export function page_(items: unknown[], overrides: Record<string, unknown> = {}) {
  return {
    items,
    total: items.length,
    limit: 25,
    offset: 0,
    next_offset: null,
    ...overrides,
  };
}

export const DASHBOARD = {
  findings_by_status: { open: 3, acknowledged: 1, resolved: 2 },
  findings_by_category: { output_dlp: 4, prompt_injection: 2 },
  findings_by_severity: { critical: 1, high: 2, medium: 3 },
  incidents_by_status: { open: 1, closed: 4 },
  assurance_runs: 5,
};

export const COVERAGE = {
  overall_score: 0.83,
  categories: [
    { category: "prompt_injection", score: 1, reason_codes: [] },
    { category: "output_dlp", score: 1, reason_codes: [] },
    { category: "mcp_trust", score: 0, reason_codes: ["coverage:not_configured"] },
  ],
};

export const AI_SYSTEMS = [
  {
    id: "11111111-1111-4111-8111-000000000001",
    organization_id: ORGANIZATION_ID,
    created_at: "2026-01-01T10:00:00Z",
    updated_at: "2026-01-01T10:00:00Z",
    source_record_id: null,
    version: 1,
    name: "Support Copilot",
    purpose: "Answer customer support tickets",
    environment: "production",
    owner: "team-support@example.test",
    approved_use: "Tier-1 triage",
    lifecycle_state: "active",
    trust_state: "trusted",
  },
  {
    id: "11111111-1111-4111-8111-000000000002",
    organization_id: ORGANIZATION_ID,
    created_at: "2026-01-02T10:00:00Z",
    updated_at: "2026-01-02T10:00:00Z",
    source_record_id: null,
    version: 1,
    name: "Unreviewed Shadow Agent",
    purpose: "Discovered via egress scan",
    environment: "development",
    owner: "",
    approved_use: null,
    lifecycle_state: "draft",
    trust_state: "untrusted",
  },
];

export const CONNECTOR_CAPABILITIES = {
  connector_id: "mcp.tool_catalog",
  display_name: "MCP tool catalog",
  scope: ["mcp:tools:list"],
  requested_permissions: ["mcp.catalog.read"],
  rate_limit_per_minute: 60,
  data_classes: ["tool_metadata", "tool_schema"],
  collection_mode: "full",
  checkpoint_strategy: "content_hash",
  partial_failure_behavior: "continue_and_report",
  revocation_procedure: "Revoke the MCP server's registry entry and delete the secret reference.",
  supports_actions: false,
};

export interface ApiOverrides {
  identity?: unknown;
  /** Route substring -> handler, taking precedence over the defaults. */
  routes?: Record<string, (route: Route) => Promise<void> | void>;
}

function json(route: Route, body: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
}

export function errorBody(code: string, message: string) {
  return { error: { code, message, request_id: "e2e-request-id", details: [] } };
}

export async function stubApi(page: Page, overrides: ApiOverrides = {}) {
  await page.route("**/api/v1/**", async (route) => {
    const url = route.request().url();

    for (const [match, handler] of Object.entries(overrides.routes ?? {})) {
      if (url.includes(match)) {
        await handler(route);
        return;
      }
    }

    if (url.includes("/whoami")) return json(route, overrides.identity ?? ADMIN_IDENTITY);
    if (url.includes("/investigation/dashboard")) return json(route, DASHBOARD);
    if (url.includes("/investigation/coverage")) return json(route, COVERAGE);
    if (url.includes("/registry/ai-systems")) return json(route, page_(AI_SYSTEMS));
    // `/connectors/<id>/capabilities` is one connector's §2.4 declaration.
    if (url.includes("/capabilities")) return json(route, CONNECTOR_CAPABILITIES);
    // `/connectors` itself is a plain list of ids, not a page envelope.
    if (url.endsWith("/connectors")) return json(route, ["mcp.tool_catalog"]);
    return json(route, page_([]));
  });
}

/** Signs in by seeding the session token the app reads on start-up. */
export async function signIn(page: Page) {
  await page.addInitScript(() => {
    window.sessionStorage.setItem("agentguard.session_token", "e2e-token");
  });
}

export const test = base.extend<{ signedIn: Page }>({
  signedIn: async ({ page }, use) => {
    await signIn(page);
    await stubApi(page);
    await page.goto("/");
    await use(page);
  },
});

export { expect };
