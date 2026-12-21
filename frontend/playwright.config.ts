/**
 * Playwright configuration (spec §7.1's mandatory test stack, FR-043 and
 * NFR-008).
 *
 * FR-043 ("The UI provides loading, empty, error, permission and degraded
 * states") is verified by "Playwright test", and NFR-008 ("UI is keyboard
 * accessible and meets defined contrast and labeling criteria") by
 * "Accessibility audit". Neither was verifiable before, because no
 * browser-automation infrastructure existed in this repository -
 * `KNOWN_LIMITATIONS.md` §13 recorded that honestly. This config, and the
 * specs under `e2e/`, are what replace that entry.
 *
 * The suite drives the **real production bundle** through `vite preview`
 * (not the dev server), with the API stubbed at the network layer by
 * Playwright's own routing. That combination is deliberate: it exercises the
 * built artifact a deployment actually ships, while keeping the run
 * hermetic - no Postgres, no Keycloak, no flaky external dependency - so
 * these tests can gate every pull request rather than only a nightly build.
 */

import { defineConfig, devices } from "@playwright/test";

const PORT = 4173;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  // A test that only passes on a retry is a flaky test; in CI it should fail
  // loudly rather than be papered over.
  retries: 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : [["list"]],
  timeout: 30_000,
  expect: { timeout: 10_000 },

  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },

  projects: [
    {
      name: "chromium-desktop",
      use: { ...devices["Desktop Chrome"] },
      // The responsive suite asserts the phone layout; running it at desktop
      // width would fail for the right reason but the wrong project.
      testIgnore: /responsive\.spec\.ts/,
    },
    {
      // §6.1 requires a *responsive* application, so the phone layout - the
      // off-canvas drawer and the stacked tables - is tested, not assumed.
      name: "chromium-mobile",
      use: { ...devices["Pixel 7"] },
      testMatch: /responsive\.spec\.ts/,
    },
  ],

  webServer: {
    command: `npm run preview -- --port ${PORT} --strictPort`,
    url: `http://127.0.0.1:${PORT}`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
