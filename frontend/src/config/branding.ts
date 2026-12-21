/**
 * Configuration-driven branding (spec §6.6).
 *
 *   "Do not hard-code names, logos or organization-specific text throughout
 *    components. Support configuration-driven title, logo, accent color and
 *    footer text without changing domain code."
 *
 * Every product name, mark and footer string the shell renders is read from
 * here, and each can be overridden at build time by a `VITE_BRAND_*`
 * environment variable - so a deployment rebrands without a code change and
 * without touching a single view.
 *
 * The mark is an inline SVG string rather than an image URL: §6.6 also
 * forbids depending on external icon/font CDNs in restricted deployments, and
 * an inline mark cannot become a network request.
 */

const env = import.meta.env;

export interface Branding {
  productName: string;
  tagline: string;
  footerText: string;
  /** Overrides the `--brand-accent` token at runtime when set. */
  accentColor: string | null;
  markSvg: string;
}

const DEFAULT_MARK = `
<svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
  <path d="M12 2.5 4 5.8v6c0 4.7 3.2 8.6 8 9.7 4.8-1.1 8-5 8-9.7v-6L12 2.5Z"
        stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/>
  <path d="m8.6 12.2 2.4 2.4 4.4-4.8" stroke="currentColor" stroke-width="1.6"
        stroke-linecap="round" stroke-linejoin="round"/>
</svg>`.trim();

export const branding: Branding = {
  productName: env.VITE_BRAND_NAME ?? "AgentGuard",
  tagline: env.VITE_BRAND_TAGLINE ?? "AI, LLM, Agent, RAG & MCP security",
  footerText:
    env.VITE_BRAND_FOOTER ?? "Local workspace. Verify AI answers against the source. High-risk actions disabled by default.",
  accentColor: env.VITE_BRAND_ACCENT ?? null,
  markSvg: env.VITE_BRAND_MARK_SVG ?? DEFAULT_MARK,
};

/** Applies the configured accent to the token layer, if one is set. */
export function applyBranding(): void {
  if (branding.accentColor) {
    document.documentElement.style.setProperty("--brand-accent", branding.accentColor);
  }
}
