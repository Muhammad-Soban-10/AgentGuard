/**
 * §6.1 evidence: "Responsive React application".
 *
 * Runs on the `chromium-mobile` project (a Pixel 7 viewport), so these
 * assertions describe what a phone user actually gets rather than what a
 * media query claims. The two things that have to be true at phone width:
 * the navigation must be reachable without a permanently-visible sidebar,
 * and a wide security table must not force horizontal scrolling.
 */

import { expect, test } from "./fixtures";

test.describe("phone layout", () => {
  test("the sidebar is a drawer, opened and closed from the header", async ({ signedIn }) => {
    const nav = signedIn.getByRole("navigation", { name: "Primary" });
    const toggle = signedIn.getByRole("button", { name: /Open navigation/ });

    await expect(toggle).toBeVisible();
    // Off-canvas: present in the DOM (so it is still in the tab order after
    // opening) but not occupying the viewport.
    await expect(nav).not.toBeInViewport();

    await toggle.click();
    await expect(nav).toBeInViewport();

    await signedIn.keyboard.press("Escape");
    await expect(nav).not.toBeInViewport();
  });

  test("tapping a link closes the drawer it was opened from", async ({ signedIn }) => {
    await signedIn.getByRole("button", { name: /Open navigation/ }).click();
    const nav = signedIn.getByRole("navigation", { name: "Primary" });

    await nav.getByRole("link", { name: /Gateway decisions/ }).click();

    await expect(signedIn.getByRole("heading", { name: "Gateway decisions" })).toBeVisible();
    await expect(nav).not.toBeInViewport();
  });

  test("no view scrolls horizontally", async ({ signedIn }) => {
    for (const path of ["/", "/registry", "/gateway", "/audit"]) {
      await signedIn.goto(path);
      await expect(signedIn.getByRole("heading", { level: 1 })).toBeVisible();

      const overflow = await signedIn.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      // A couple of pixels of sub-pixel rounding is not a horizontal scroll.
      expect(overflow, `${path} scrolls horizontally by ${overflow}px`).toBeLessThanOrEqual(2);
    }
  });

  test("table rows stack into labelled cards instead of scrolling sideways", async ({
    signedIn,
  }) => {
    await signedIn.goto("/registry");
    await expect(signedIn.getByText("Support Copilot")).toBeVisible();

    // Each cell carries its column name, which the stacked layout renders
    // in place of the (hidden) table header.
    const cell = signedIn.locator("td[data-label='Name']").first();
    await expect(cell).toHaveAttribute("data-label", "Name");
    await expect(signedIn.locator("thead")).not.toBeInViewport();
  });
});
