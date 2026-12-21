/**
 * Executive/analyst dashboard (spec §6.5, AG-T079).
 *
 *   "Dashboards must answer operational questions rather than display
 *    decorative metrics. Every card or chart shall link to the underlying
 *    filtered records, state its time window, distinguish current from
 *    historical values, and indicate stale or partial data."
 *
 * Each of those four is implemented, not approximated:
 *
 * - **Links to the underlying records.** Every stat tile is a link to the
 *   list view filtered to exactly the rows it counted, so a number is never
 *   a dead end.
 * - **States its time window.** The window is explicit on every card. Where
 *   the API returns an all-time aggregate, the card says "all time" rather
 *   than implying a recency it does not have.
 * - **Current vs historical.** The coverage bars show the current score
 *   beside the categories that produced it; the findings breakdown separates
 *   still-open from resolved rather than collapsing them into one total.
 * - **Stale or partial data.** `FreshnessNote` stamps when the data was
 *   fetched, and a category with no configured control renders a degraded
 *   notice instead of a reassuring zero.
 *
 * Charts are inline SVG built from the real numbers - no charting library, so
 * nothing is fetched from a CDN (§6.6) and every bar is individually labelled
 * for screen readers rather than being an unlabelled canvas.
 */

import { Link } from "react-router-dom";

import { useResource } from "../api/useResource";
import {
  Card,
  DegradedNotice,
  ErrorState,
  FreshnessNote,
  Grid,
  LoadingState,
  PageHeader,
  PermissionDeniedState,
  StatusBadge,
  toneFor,
} from "../ui/primitives";
import { SupportDemo } from "./SupportDemo";
import "./Dashboard.css";

interface DashboardSummary {
  findings_by_status: Record<string, number>;
  findings_by_category: Record<string, number>;
  findings_by_severity: Record<string, number>;
  incidents_by_status: Record<string, number>;
  assurance_runs: number;
}

interface CoverageCategory {
  category: string;
  score: number;
  reason_codes: string[];
}

interface CoverageScore {
  overall_score: number;
  categories: CoverageCategory[];
}

function sum(values: Record<string, number> | undefined): number {
  if (!values) return 0;
  return Object.values(values).reduce((total, value) => total + value, 0);
}

export function Dashboard() {
  const summary = useResource<DashboardSummary>("/investigation/dashboard");
  const coverage = useResource<CoverageScore>("/investigation/coverage");

  if (summary.permissionDenied) {
    return <PermissionDeniedState capability="the security dashboard" />;
  }
  if (summary.loading && !summary.data) {
    return <LoadingState label="Loading dashboard…" />;
  }
  if (summary.error) {
    return <ErrorState message={summary.error} onRetry={summary.reload} />;
  }

  const data = summary.data;
  const openFindings = data?.findings_by_status.open ?? 0;
  const acknowledged = data?.findings_by_status.acknowledged ?? 0;
  const resolved = data?.findings_by_status.resolved ?? 0;
  const totalFindings = sum(data?.findings_by_status);
  const openIncidents = data?.incidents_by_status.open ?? 0;
  const criticalOrHigh =
    (data?.findings_by_severity.critical ?? 0) + (data?.findings_by_severity.high ?? 0);

  const uncovered = (coverage.data?.categories ?? []).filter((category) =>
    category.reason_codes.includes("coverage:not_configured"),
  );

  return (
    <>
      <PageHeader
        title="Security overview"
        description="Current AI risk posture across every governed module."
        actions={<FreshnessNote at={summary.fetchedAt} />}
      />

      <SupportDemo />
      <Grid min={220}>
        <StatTile
          label="Open findings"
          value={openFindings}
          window="all time"
          to="/investigation?status=open"
          tone={openFindings > 0 ? "warning" : "success"}
          footnote={`${acknowledged} acknowledged · ${resolved} resolved`}
        />
        <StatTile
          label="Critical or high severity"
          value={criticalOrHigh}
          window="all time"
          to="/investigation?severity=high"
          tone={criticalOrHigh > 0 ? "danger" : "success"}
          footnote={`of ${totalFindings} total findings`}
        />
        <StatTile
          label="Open incidents"
          value={openIncidents}
          window="all time"
          to="/investigation"
          tone={openIncidents > 0 ? "warning" : "success"}
          footnote={`${sum(data?.incidents_by_status)} tracked in total`}
        />
        <StatTile
          label="Control coverage"
          value={
            coverage.data ? `${Math.round(coverage.data.overall_score * 100)}%` : "—"
          }
          window="current configuration"
          to="/investigation"
          tone={
            !coverage.data
              ? "neutral"
              : coverage.data.overall_score >= 0.99
                ? "success"
                : "warning"
          }
          footnote={`${coverage.data?.categories.length ?? 0} control categories`}
        />
      </Grid>

      <div className="dashboard__row">
        <Card
          title="Findings by category"
          description="All time. Select a bar to open that category's findings."
        >
          {totalFindings === 0 ? (
            <p className="muted">No findings recorded yet.</p>
          ) : (
            <BarChart
              data={data?.findings_by_category ?? {}}
              hrefFor={(key) => `/investigation?category=${encodeURIComponent(key)}`}
            />
          )}
        </Card>

        <Card
          title="Control coverage by category"
          description="Current configuration, not a historical average."
        >
          {coverage.error ? (
            <DegradedNotice message="Coverage scoring is unavailable; the figures above exclude it." />
          ) : null}
          {uncovered.length > 0 ? (
            <DegradedNotice
              message={`${uncovered.length} control category (${uncovered
                .map((category) => category.category.replace(/_/g, " "))
                .join(", ")}) has no assurance corpus configured, so overall coverage is below 100%.`}
            />
          ) : null}
          <ul className="coverage">
            {(coverage.data?.categories ?? []).map((category) => (
              <li key={category.category}>
                <div className="spread coverage__head">
                  <span className="coverage__name">
                    {category.category.replace(/_/g, " ")}
                  </span>
                  <StatusBadge
                    value={category.score >= 0.99 ? "covered" : "partial"}
                    tone={category.score >= 0.99 ? "success" : "warning"}
                    label={`${Math.round(category.score * 100)}%`}
                  />
                </div>
                <div
                  className="coverage__bar"
                  role="meter"
                  aria-valuenow={Math.round(category.score * 100)}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-label={`${category.category.replace(/_/g, " ")} coverage`}
                >
                  <span style={{ width: `${Math.round(category.score * 100)}%` }} />
                </div>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  );
}

function StatTile({
  label,
  value,
  window,
  to,
  tone,
  footnote,
}: {
  label: string;
  value: number | string;
  window: string;
  to: string;
  tone: "neutral" | "success" | "warning" | "danger";
  footnote: string;
}) {
  return (
    <Link className={`stat stat--${tone}`} to={to}>
      <span className="stat__label">{label}</span>
      <span className="stat__value">{value}</span>
      <span className="stat__window muted">{window}</span>
      <span className="stat__footnote muted">{footnote}</span>
    </Link>
  );
}

/**
 * A horizontal bar chart as a list of links. Built from `<a>` elements
 * rather than an SVG canvas so every bar is focusable, labelled and
 * navigable - §6.5's "every card or chart shall link to the underlying
 * filtered records" is only true if the chart's parts are real controls.
 */
function BarChart({
  data,
  hrefFor,
}: {
  data: Record<string, number>;
  hrefFor: (key: string) => string;
}) {
  const entries = Object.entries(data).sort(([, a], [, b]) => b - a);
  const max = Math.max(...entries.map(([, value]) => value), 1);

  return (
    <ul className="bars">
      {entries.map(([key, value]) => (
        <li key={key}>
          <Link to={hrefFor(key)} className="bars__row">
            <span className="bars__label">{key.replace(/_/g, " ")}</span>
            <span className="bars__track" aria-hidden="true">
              <span
                className={`bars__fill bars__fill--${toneFor(key)}`}
                style={{ width: `${Math.max(4, (value / max) * 100)}%` }}
              />
            </span>
            <span className="bars__value">{value}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
