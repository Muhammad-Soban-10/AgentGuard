/**
 * Shared UI primitives (spec §6.1, §6.4, §6.6, NFR-008).
 *
 * Every view composes these instead of hand-rolling its own table, badge or
 * empty state. Two reasons that matters beyond tidiness:
 *
 * - §6.1 makes "loading, empty, error, permission-denied, partial/degraded
 *   and long-job states" mandatory. Having one implementation of each means a
 *   new view gets all six by construction rather than by remembering.
 * - NFR-008's status requirement is "non-color status cues". `StatusBadge`
 *   therefore always renders a text label and a shape, never colour alone -
 *   which a per-view `<span className="red">` could not guarantee.
 */

import type { ReactNode } from "react";

import "./primitives.css";

export type Tone = "neutral" | "info" | "success" | "warning" | "danger";

/* --- layout ------------------------------------------------------------- */

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <header className="page-header">
      <div className="page-header__text">
        <h1>{title}</h1>
        {description ? <p className="secondary">{description}</p> : null}
      </div>
      {actions ? <div className="page-header__actions">{actions}</div> : null}
    </header>
  );
}

export function Card({
  title,
  description,
  actions,
  children,
  as: Element = "section",
}: {
  title?: string;
  description?: string;
  actions?: ReactNode;
  children: ReactNode;
  as?: "section" | "div" | "article";
}) {
  return (
    <Element className="card">
      {title || actions ? (
        <div className="card__head">
          <div>
            {title ? <h2 className="card__title">{title}</h2> : null}
            {description ? <p className="card__description muted">{description}</p> : null}
          </div>
          {actions ? <div className="card__actions">{actions}</div> : null}
        </div>
      ) : null}
      <div className="card__body">{children}</div>
    </Element>
  );
}

export function Grid({ children, min = 240 }: { children: ReactNode; min?: number }) {
  return (
    <div
      className="grid"
      style={{ gridTemplateColumns: `repeat(auto-fit, minmax(${min}px, 1fr))` }}
    >
      {children}
    </div>
  );
}

/* --- controls ------------------------------------------------------------ */

export function Button({
  children,
  variant = "secondary",
  type = "button",
  ...rest
}: {
  children: ReactNode;
  variant?: "primary" | "secondary" | "ghost" | "danger";
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type={type} className={`btn btn--${variant}`} {...rest}>
      {children}
    </button>
  );
}

export function Field({
  label,
  hint,
  htmlFor,
  children,
}: {
  label: string;
  hint?: string;
  htmlFor: string;
  children: ReactNode;
}) {
  const hintId = hint ? `${htmlFor}-hint` : undefined;
  return (
    <div className="field">
      <label className="field__label" htmlFor={htmlFor}>
        {label}
      </label>
      {children}
      {hint ? (
        <p className="field__hint muted" id={hintId}>
          {hint}
        </p>
      ) : null}
    </div>
  );
}

/* --- status ------------------------------------------------------------- */

/** Maps a domain value to a tone. Kept as one table so "high severity is
 *  danger" is decided once rather than per view. */
const TONE_BY_VALUE: Record<string, Tone> = {
  // severities / risk
  critical: "danger",
  high: "danger",
  medium: "warning",
  low: "success",
  info: "info",
  // decisions
  allow: "success",
  allowed: "success",
  block: "danger",
  blocked: "danger",
  deny: "danger",
  denied: "danger",
  modify: "warning",
  redact: "warning",
  sandbox: "info",
  require_approval: "warning",
  approval: "warning",
  // lifecycle / trust
  active: "success",
  approved: "success",
  trusted: "success",
  healthy: "success",
  success: "success",
  pending: "warning",
  degraded: "warning",
  untrusted: "warning",
  draft: "neutral",
  quarantined: "danger",
  revoked: "danger",
  failed: "danger",
  failure: "danger",
  unavailable: "danger",
  expired: "neutral",
  resolved: "success",
  completed: "success",
  cancelled: "neutral",
  open: "warning",
  acknowledged: "info",
  false_positive: "neutral",
};

export function toneFor(value: string | null | undefined): Tone {
  if (!value) return "neutral";
  return TONE_BY_VALUE[value.toLowerCase()] ?? "neutral";
}

/**
 * A status pill. Always carries its own text and a shape marker, so status is
 * never conveyed by colour alone (NFR-008 / WCAG 1.4.1).
 */
export function StatusBadge({
  value,
  tone,
  label,
}: {
  value: string | null | undefined;
  tone?: Tone;
  label?: string;
}) {
  const resolved = tone ?? toneFor(value);
  const text = label ?? (value ? value.replace(/_/g, " ") : "unknown");
  return (
    <span className={`badge badge--${resolved}`}>
      <span aria-hidden="true" className="badge__marker" />
      {text}
    </span>
  );
}

/* --- state placeholders -------------------------------------------------- */

export function LoadingState({ label }: { label: string }) {
  return (
    <div className="placeholder" role="status" aria-live="polite">
      <span className="placeholder__spinner" aria-hidden="true" />
      {label}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="placeholder placeholder--empty">
      <p className="placeholder__title">{title}</p>
      {description ? <p className="muted">{description}</p> : null}
      {action}
    </div>
  );
}

export function ErrorState({
  title = "Something went wrong",
  message,
  onRetry,
}: {
  title?: string;
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div className="placeholder placeholder--error" role="alert">
      <p className="placeholder__title">{title}</p>
      <p className="secondary">{message}</p>
      {onRetry ? (
        <Button variant="secondary" onClick={onRetry}>
          Try again
        </Button>
      ) : null}
    </div>
  );
}

/**
 * The permission-denied state §6.1 requires as its own case. Deliberately
 * distinct from a generic error: the backend is authoritative for
 * authorization, and a user who lacks a permission needs to be told that
 * plainly rather than shown a failure they might retry forever.
 */
export function PermissionDeniedState({ capability }: { capability: string }) {
  return (
    <div className="placeholder placeholder--denied" role="status">
      <p className="placeholder__title">You do not have access to {capability}</p>
      <p className="muted">
        Your role does not include this permission. Ask an administrator if you need it.
      </p>
    </div>
  );
}

/**
 * The partial/degraded state §6.1 requires. Used when a view rendered, but
 * something it depends on is stale or unavailable - so the data on screen is
 * shown *and* qualified, rather than silently presented as complete.
 */
export function DegradedNotice({ message }: { message: string }) {
  return (
    <p className="degraded" role="status">
      <span aria-hidden="true" className="degraded__marker" />
      {message}
    </p>
  );
}

export function FreshnessNote({ at }: { at: Date | null }) {
  if (!at) return null;
  return (
    <p className="muted freshness">
      As of{" "}
      <time dateTime={at.toISOString()}>
        {at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
      </time>
    </p>
  );
}
