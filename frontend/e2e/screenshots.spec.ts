/**
 * Captures a screenshot of each primary view.
 *
 * Not a test - it asserts nothing - but kept alongside the suite because it
 * reuses exactly the same stubbed API and the same production bundle, so the
 * images are of the real application rather than a mock-up. Useful for a
 * design review, a status report, or a handover walkthrough.
 *
 * Run with: npx playwright test screenshots --project=chromium-desktop
 * Output:   frontend/screenshots/
 */

import { test } from "./fixtures";

const VIEWS = [
  { path: "/", file: "01-dashboard" },
  { path: "/registry", file: "02-registry" },
  { path: "/mcp-trust", file: "03-mcp-trust" },
  { path: "/gateway", file: "04-gateway-decisions" },
  { path: "/sessions", file: "05-agent-sessions" },
  { path: "/memory", file: "06-memory-risk" },
  { path: "/output-dlp", file: "07-output-dlp" },
  { path: "/audit", file: "08-audit-trail" },
  { path: "/connectors", file: "09-connectors" },
];

test.describe("screenshots", () => {
  test.use({ colorScheme: "dark", viewport: { width: 1440, height: 900 } });

  for (const view of VIEWS) {
    test(`capture ${view.file}`, async ({ signedIn }) => {
      await signedIn.goto(view.path);
      await signedIn.getByRole("heading", { level: 1 }).waitFor();
      // Let the freshness timestamp and any in-flight list settle so the
      // capture is of a resolved page, not a loading one.
      await signedIn.waitForTimeout(400);
      await signedIn.screenshot({ path: `screenshots/${view.file}.png`, fullPage: true });
    });
  }

  test("capture 10-signin", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("button", { name: /^Sign in$/ }).waitFor();
    await page.screenshot({ path: "screenshots/10-signin.png", fullPage: true });
  });
});

test.describe("screenshots (light theme)", () => {
  test.use({ colorScheme: "light", viewport: { width: 1440, height: 900 } });

  test("capture 11-dashboard-light", async ({ signedIn }) => {
    await signedIn.goto("/");
    await signedIn.getByRole("heading", { level: 1 }).waitFor();
    await signedIn.waitForTimeout(400);
    await signedIn.screenshot({ path: "screenshots/11-dashboard-light.png", fullPage: true });
  });
});

test.describe("screenshots (phone)", () => {
  test.use({ colorScheme: "dark", viewport: { width: 390, height: 844 } });

  test("capture 12-registry-phone", async ({ signedIn }) => {
    await signedIn.goto("/registry");
    await signedIn.getByRole("heading", { level: 1 }).waitFor();
    await signedIn.waitForTimeout(400);
    await signedIn.screenshot({ path: "screenshots/12-registry-phone.png", fullPage: true });
  });
});
