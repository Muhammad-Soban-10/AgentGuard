/**
 * Minimal typings for `jest-axe`, which ships none of its own.
 *
 * Declared here rather than pulling in a community `@types` package: this is
 * the entire surface the accessibility tests use, and §7.3 asks for
 * dependencies to be justified rather than accumulated.
 */
declare module "jest-axe" {
  interface AxeViolationNode {
    html: string;
    target: string[];
    failureSummary?: string;
  }

  interface AxeViolation {
    id: string;
    impact: string | null;
    description: string;
    help: string;
    helpUrl: string;
    nodes: AxeViolationNode[];
  }

  export interface AxeResults {
    violations: AxeViolation[];
    passes: unknown[];
    incomplete: unknown[];
    inapplicable: unknown[];
  }

  export function axe(
    container: Element | Document,
    options?: Record<string, unknown>,
  ): Promise<AxeResults>;

  export function configureAxe(
    options?: Record<string, unknown>,
  ): (container: Element | Document) => Promise<AxeResults>;
}
