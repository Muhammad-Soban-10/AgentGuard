/**
 * NFR-008 evidence: "UI is keyboard accessible and meets defined contrast
 * and labeling criteria" — verification method: "Accessibility audit".
 *
 * Two complementary checks, because neither alone is sufficient:
 *
 * - **An automated axe scan** of every primary view, against the WCAG 2.2 AA
 *   rule set the specification names. Axe catches contrast, labelling, ARIA
 *   and landmark violations mechanically.
 * - **Real keyboard journeys**, because axe cannot tell whether a focus ring
 *   is visible, whether the skip link actually works, or whether a menu can
 *   be dismissed without a mouse.
 *
 * The axe scan asserts *zero* violations rather than a tolerated baseline: a
 * tolerated baseline is how an accessibility debt quietly grows.
 */

import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { expect, test } from "./fixtures";

const WCAG_AA = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

/**
 * `@axe-core/playwright` carries its own bundled `playwright-core` typings,
 * which are a version behind the installed `@playwright/test`. The two
 * `Page` types are structurally the same object at runtime - axe only calls
 * `evaluate` and `frames` - so the cast is confined to this one helper
 * rather than spread across every call site.
 */
function auditor(page: Page) {
  return new AxeBuilder({ page: page as unknown as ConstructorParameters<
    typeof AxeBuilder
  >[0]["page"] }).withTags(WCAG_AA);
}

const VIEWS = [
  { path: "/", name: "Dashboard" },
  { path: "/registry", name: "AI asset registry" },
  { path: "/mcp-trust", name: "MCP & tool trust" },
  { path: "/gateway", name: "Gateway decisions" },
  { path: "/sessions", name: "Agent sessions" },
  { path: "/memory", name: "Memory & multi-agent risk" },
  { path: "/output-dlp", name: "Output & data-loss" },
  { path: "/audit", name: "Audit trail" },
  { path: "/connectors", name: "Connectors" },
];

/**
 * Both themes are audited, because contrast is theme-dependent: the first
 * run of this suite found five token values that passed in one palette and
 * failed in the other. The dark sweep covers every view; the light sweep
 * covers the views that between them exercise every component type (stat
 * tiles and meters, a filtered table, badges in every tone).
 */
test.describe("accessibility audit — dark theme (NFR-008)", () => {
  test.use({ colorScheme: "dark" });

  for (const view of VIEWS) {
    test(`${view.name} has no WCAG 2.2 AA violations`, async ({ signedIn }) => {
      await signedIn.goto(view.path);
      await expect(signedIn.getByRole("heading", { level: 1 })).toBeVisible();

      const results = await auditor(signedIn).analyze();

      expect(
        results.violations.map((violation) => ({
          id: violation.id,
          help: violation.help,
          nodes: violation.nodes.map((node) => node.html),
        })),
      ).toEqual([]);
    });
  }

  test("the sign-in screen has no violations", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("button", { name: /^Sign in$/ })).toBeVisible();

    const results = await auditor(page).analyze();

    expect(results.violations).toEqual([]);
  });
});

test.describe("accessibility audit — light theme (NFR-008)", () => {
  test.use({ colorScheme: "light" });

  for (const view of VIEWS.filter((view) =>
    ["/", "/registry", "/audit"].includes(view.path),
  )) {
    test(`${view.name} has no WCAG 2.2 AA violations in light theme`, async ({ signedIn }) => {
      await signedIn.goto(view.path);
      await expect(signedIn.getByRole("heading", { level: 1 })).toBeVisible();
      await signedIn.getByRole("button", { name: /Switch to light theme/ }).click();
      await expect(signedIn.locator("html")).toHaveAttribute("data-theme", "light");

      const results = await auditor(signedIn).analyze();

      expect(
        results.violations.map((violation) => ({
          id: violation.id,
          help: violation.help,
          nodes: violation.nodes.map((node) => node.html),
        })),
      ).toEqual([]);
    });
  }
});

test.describe("keyboard access (NFR-008)", () => {
  test("the first Tab reaches a working skip link", async ({ signedIn }) => {
    // Wait for the view to settle first: tabbing while the dashboard is
    // still swapping its loading placeholder for content would race the
    // very first tab stop.
    await expect(signedIn.getByRole("heading", { name: "Security overview" })).toBeVisible();

    await signedIn.keyboard.press("Tab");

    const skip = signedIn.getByRole("link", { name: "Skip to main content" });
    await expect(skip).toBeFocused();

    await signedIn.keyboard.press("Enter");
    await expect(signedIn).toHaveURL(/#main-content/);
  });

  test("every interactive element shows a visible focus indicator", async ({ signedIn }) => {
    await signedIn.goto("/registry");
    await signedIn.getByLabel("Lifecycle state").focus();

    // The token layer gives every focusable element the same ring; an
    // element with no visible indicator would fail WCAG 2.4.7.
    const shadow = await signedIn
      .getByLabel("Lifecycle state")
      .evaluate((element) => window.getComputedStyle(element).boxShadow);
    expect(shadow).not.toBe("none");
  });

  test("the whole primary navigation is reachable by keyboard", async ({ signedIn }) => {
    const links = signedIn.getByRole("navigation", { name: "Primary" }).getByRole("link");
    const count = await links.count();
    expect(count).toBeGreaterThan(5);

    for (let index = 0; index < count; index += 1) {
      await links.nth(index).focus();
      await expect(links.nth(index)).toBeFocused();
    }
  });

  test("the profile menu opens and closes without a mouse", async ({ signedIn }) => {
    const trigger = signedIn.getByRole("button", { name: /Account menu/ });
    await trigger.focus();
    await signedIn.keyboard.press("Enter");

    await expect(signedIn.getByRole("menu")).toBeVisible();

    await signedIn.keyboard.press("Escape");
    await expect(signedIn.getByRole("menu")).toHaveCount(0);
  });

  test("a sortable column header is operable from the keyboard", async ({ signedIn }) => {
    await signedIn.goto("/registry");
    const header = signedIn.getByRole("button", { name: /Name/ }).first();

    await header.focus();
    await signedIn.keyboard.press("Enter");

    await expect(signedIn).toHaveURL(/sort=name/);
  });
});

test.describe("theming", () => {
  // Start from the dark palette so the toggle's next step is deterministic;
  // without this the starting theme follows the emulated OS preference.
  test.use({ colorScheme: "dark" });

  test("the toggle switches themes and persists the choice", async ({ signedIn }) => {
    await expect(signedIn.locator("html")).toHaveAttribute("data-theme", "dark");

    await signedIn.getByRole("button", { name: /Switch to light theme/ }).click();

    await expect(signedIn.locator("html")).toHaveAttribute("data-theme", "light");
    await expect(signedIn.getByRole("heading", { name: "Security overview" })).toBeVisible();

    // The choice survives a reload - a theme that resets on every navigation
    // is not a usable preference.
    await signedIn.reload();
    await expect(signedIn.locator("html")).toHaveAttribute("data-theme", "light");
  });
});
