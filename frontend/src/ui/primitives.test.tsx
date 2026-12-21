import { render, screen } from "@testing-library/react";
import { axe } from "jest-axe";
import { describe, expect, it } from "vitest";

import {
  DegradedNotice,
  EmptyState,
  ErrorState,
  LoadingState,
  PermissionDeniedState,
  StatusBadge,
  toneFor,
} from "./primitives";

/**
 * NFR-008 / WCAG evidence for the shared primitives.
 *
 * The property under test throughout is that **status is never conveyed by
 * colour alone** (WCAG 1.4.1). A badge always carries its own text, and its
 * shape marker differs per tone - so the same information survives
 * greyscale, a colour-vision deficiency, and a screen reader.
 */

describe("StatusBadge", () => {
  it("always renders a readable text label, not just a colour", () => {
    render(<StatusBadge value="high" />);
    expect(screen.getByText("high")).toBeInTheDocument();
  });

  it("renders underscored enum values as readable words", () => {
    render(<StatusBadge value="false_positive" />);
    expect(screen.getByText("false positive")).toBeInTheDocument();
  });

  it("hides the decorative shape marker from assistive technology", () => {
    const { container } = render(<StatusBadge value="denied" />);
    const marker = container.querySelector(".badge__marker");
    expect(marker).toHaveAttribute("aria-hidden", "true");
  });

  it("falls back to a neutral, labelled state for an unknown value", () => {
    render(<StatusBadge value={null} />);
    expect(screen.getByText("unknown")).toBeInTheDocument();
  });

  it("maps domain values to tones consistently", () => {
    expect(toneFor("critical")).toBe("danger");
    expect(toneFor("blocked")).toBe("danger");
    expect(toneFor("require_approval")).toBe("warning");
    expect(toneFor("trusted")).toBe("success");
    expect(toneFor("something-unmapped")).toBe("neutral");
  });
});

describe("state placeholders", () => {
  it("announces loading politely rather than silently", () => {
    render(<LoadingState label="Loading findings…" />);
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("Loading findings…");
    expect(status).toHaveAttribute("aria-live", "polite");
  });

  it("renders an error as an assertive alert", () => {
    render(<ErrorState message="The API is unreachable" />);
    expect(screen.getByRole("alert")).toHaveTextContent("The API is unreachable");
  });

  it("distinguishes a permission denial from a failure", () => {
    render(<PermissionDeniedState capability="the audit trail" />);
    // Not an alert: nothing failed, and retrying will not help.
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      /You do not have access to the audit trail/,
    );
  });

  it("qualifies partial data instead of presenting it as complete", () => {
    render(<DegradedNotice message="Coverage scoring is unavailable" />);
    expect(screen.getByRole("status")).toHaveTextContent("Coverage scoring is unavailable");
  });

  it("offers a retry only when one is possible", () => {
    const { rerender } = render(<ErrorState message="boom" />);
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();

    rerender(<ErrorState message="boom" onRetry={() => {}} />);
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("accessibility", () => {
  it("has no axe violations across the status and state primitives", async () => {
    const { container } = render(
      <main>
        <h1>Primitives</h1>
        <StatusBadge value="critical" />
        <StatusBadge value="trusted" />
        <LoadingState label="Loading" />
        <EmptyState title="Nothing here" description="Try clearing the filters" />
        <ErrorState message="Something failed" onRetry={() => {}} />
        <PermissionDeniedState capability="the audit trail" />
        <DegradedNotice message="Partial data" />
      </main>,
    );

    const results = await axe(container);
    expect(results.violations).toEqual([]);
  });
});
