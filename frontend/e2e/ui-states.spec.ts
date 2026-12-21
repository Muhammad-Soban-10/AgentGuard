/**
 * FR-043 evidence: "The UI provides loading, empty, error, permission and
 * degraded states" — verification method: "Playwright test".
 *
 * Each of the five states is provoked deliberately, in a real browser,
 * against the real production bundle - not asserted from a unit test's
 * rendering of a component in isolation.
 */

import { errorBody, expect, page_, stubApi, signIn, test, ANALYST_IDENTITY } from "./fixtures";

test.describe("mandatory UI states (FR-043)", () => {
  test("loading: a slow response shows a polite status, not a blank page", async ({ page }) => {
    await signIn(page);
    await stubApi(page, {
      routes: {
        "/investigation/dashboard": async (route) => {
          // Long enough to observe, short enough not to slow the suite.
          await new Promise((resolve) => setTimeout(resolve, 1200));
          await route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
              findings_by_status: {},
              findings_by_category: {},
              findings_by_severity: {},
              incidents_by_status: {},
              assurance_runs: 0,
            }),
          });
        },
      },
    });

    await page.goto("/");

    // Scoped to the main region: the shell's notification area also publishes
    // a polite status, and a bare `getByRole("status")` would match both.
    await expect(
      page.getByRole("main").getByRole("status").filter({ hasText: /Loading dashboard/i }),
    ).toBeVisible();
  });

  test("empty: a list with no rows explains itself instead of showing a bare table", async ({
    page,
  }) => {
    await signIn(page);
    await stubApi(page, {
      routes: {
        "/registry/ai-systems": (route) =>
          route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify(page_([])),
          }),
      },
    });

    await page.goto("/registry");

    await expect(page.getByText(/No ai systems match these filters/i)).toBeVisible();
    await expect(page.locator("table")).toHaveCount(0);
  });

  test("error: a failed request is announced as an alert and offers a retry", async ({ page }) => {
    await signIn(page);
    await stubApi(page, {
      routes: {
        "/registry/ai-systems": (route) =>
          route.fulfill({
            status: 500,
            contentType: "application/json",
            body: JSON.stringify(errorBody("internal_error", "an internal error occurred")),
          }),
      },
    });

    await page.goto("/registry");

    await expect(page.getByRole("alert")).toContainText("an internal error occurred");
    await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  });

  test("permission denied: a refusal is distinct from a failure", async ({ page }) => {
    await signIn(page);
    await stubApi(page, {
      identity: ANALYST_IDENTITY,
      routes: {
        "/audit/records": (route) =>
          route.fulfill({
            status: 403,
            contentType: "application/json",
            body: JSON.stringify(errorBody("permission_denied", "not permitted")),
          }),
      },
    });

    await page.goto("/audit");

    await expect(page.getByText(/You do not have access to the audit trail/)).toBeVisible();
    // Not an alert: nothing failed, and retrying will not help.
    await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);
  });

  test("degraded: partial data is qualified rather than presented as complete", async ({
    page,
  }) => {
    await signIn(page);
    await stubApi(page);

    await page.goto("/");

    // The seeded coverage has one control category with no assurance corpus,
    // so the dashboard must say so rather than showing a clean 100%.
    await expect(
      page.getByText(/has no assurance corpus configured, so overall coverage is below 100%/),
    ).toBeVisible();
  });

  test("a view states when its data was fetched", async ({ signedIn }) => {
    await expect(signedIn.getByText(/^As of /)).toBeVisible();
  });
});

test.describe("navigation and URL state (§6.4)", () => {
  test("a filtered list is linkable and survives a reload", async ({ signedIn }) => {
    await signedIn.getByRole("link", { name: /AI asset registry/ }).click();
    await expect(signedIn).toHaveURL(/\/registry/);

    await signedIn.getByLabel("Lifecycle state").selectOption("active");
    await expect(signedIn).toHaveURL(/lifecycle_state=active/);

    await signedIn.reload();
    await expect(signedIn.getByLabel("Lifecycle state")).toHaveValue("active");
  });

  test("clearing filters removes them from the URL", async ({ signedIn }) => {
    await signedIn.goto("/registry?lifecycle_state=active");
    await signedIn.getByRole("button", { name: "Clear filters" }).click();

    await expect(signedIn).not.toHaveURL(/lifecycle_state/);
  });

  test("the browser back button returns to the previous view", async ({ signedIn }) => {
    await signedIn.getByRole("link", { name: /Gateway decisions/ }).click();
    await expect(signedIn.getByRole("heading", { name: "Gateway decisions" })).toBeVisible();

    await signedIn.goBack();

    await expect(signedIn.getByRole("heading", { name: "Security overview" })).toBeVisible();
  });
});
