import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * §6.6 evidence: "Use a tokenized theme for colors, spacing, typography,
 * radii, shadows and semantic states" and "Do not hard-code names, logos or
 * organization-specific text throughout components."
 *
 * The rule those requirements imply is only enforceable if something checks
 * it, so this test walks every stylesheet in `src/` and fails if a literal
 * colour appears outside the token file. Without it, "we use design tokens"
 * degrades into "we mostly use design tokens" within a few changes.
 */

const SRC = join(import.meta.dirname, "..");
const TOKENS_FILE = join(SRC, "styles", "tokens.css");

function cssFiles(directory: string): string[] {
  const found: string[] = [];
  for (const entry of readdirSync(directory)) {
    const path = join(directory, entry);
    if (statSync(path).isDirectory()) {
      found.push(...cssFiles(path));
    } else if (entry.endsWith(".css")) {
      found.push(path);
    }
  }
  return found;
}

/** `#abc`, `#aabbcc`, `rgb(...)`, `rgba(...)`, `hsl(...)`. */
const LITERAL_COLOUR = /#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(/;

describe("design tokens (§6.6)", () => {
  const stylesheets = cssFiles(SRC).filter((path) => path !== TOKENS_FILE);

  it("finds the stylesheets it is meant to be checking", () => {
    // A traversal bug that found nothing would make every assertion below
    // pass vacuously.
    expect(stylesheets.length).toBeGreaterThan(5);
  });

  for (const path of stylesheets) {
    const relative = path.slice(SRC.length + 1).replace(/\\/g, "/");

    it(`${relative} contains no literal colours`, () => {
      const offenders = readFileSync(path, "utf-8")
        .split("\n")
        .map((line, index) => ({ line: line.trim(), number: index + 1 }))
        .filter(({ line }) => !line.startsWith("*") && !line.startsWith("/*"))
        .filter(({ line }) => LITERAL_COLOUR.test(line))
        // `rgba(0, 0, 0, …)` for a scrim and a shadow is a transparency, not
        // a brand colour: it has no light/dark variant to get wrong.
        .filter(({ line }) => !/rgba\(0,\s*0,\s*0/.test(line));

      expect(offenders).toEqual([]);
    });
  }

  it("declares both a dark and a light palette", () => {
    const tokens = readFileSync(TOKENS_FILE, "utf-8");
    expect(tokens).toContain(":root {");
    expect(tokens).toContain(':root[data-theme="light"]');
  });

  it("declares every token family the specification names", () => {
    const tokens = readFileSync(TOKENS_FILE, "utf-8");
    for (const family of [
      "--brand-accent",
      "--surface-base",
      "--text-primary",
      "--space-",
      "--radius-",
      "--shadow-",
      "--font-sans",
      "--state-success",
      "--state-warning",
      "--state-danger",
      "--state-info",
      "--state-neutral",
      "--focus-ring",
    ]) {
      expect(tokens, `missing token family ${family}`).toContain(family);
    }
  });

  it("loads no fonts or icons from a external CDN", () => {
    // §6.6: "Do not rely on external icon/font CDNs in restricted
    // deployments; approved bundled assets are required."
    for (const path of [TOKENS_FILE, ...stylesheets]) {
      const contents = readFileSync(path, "utf-8");
      expect(contents).not.toContain("@import url(http");
      expect(contents).not.toContain("fonts.googleapis.com");
      expect(contents).not.toContain("cdn.");
    }
  });
});
