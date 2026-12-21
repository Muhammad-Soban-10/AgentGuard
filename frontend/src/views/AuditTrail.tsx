/**
 * Audit trail (spec §8.5, FR-039).
 *
 * The append-only record of every privileged action. Visible only to the
 * Auditor and Admin roles - the backend enforces that, and this view renders
 * the permission-denied state rather than an error if a user reaches it
 * without `audit_read`.
 *
 * Note what the `Result` column makes prominent: denials, not just successes.
 * "Who was refused what" is the half of an audit trail an incident responder
 * actually needs, so it is filterable in one click rather than buried.
 */

import { useListQuery, useResource } from "../api/useResource";
import { DataTable, FilterBar } from "../ui/DataTable";
import type { Column, Page } from "../ui/DataTable";
import {
  Card,
  Field,
  FreshnessNote,
  PageHeader,
  PermissionDeniedState,
  StatusBadge,
} from "../ui/primitives";

interface AuditRecord {
  id: string;
  created_at: string;
  actor: string;
  actor_email: string | null;
  action: string;
  target_type: string;
  target_id: string | null;
  result: string;
  reason: string | null;
  request_id: string | null;
  correlation_id: string | null;
  change_summary: Record<string, unknown>;
}

const ACTIONS = [
  "authentication",
  "permission_change",
  "connector_change",
  "policy_change",
  "evidence_access",
  "export",
  "approval",
  "state_change",
  "administrative",
];

const RESULTS = ["success", "denied", "failure"];

export function AuditTrail() {
  const query = useListQuery(["action", "result", "target_type", "target_id", "correlation_id"]);
  const { data, loading, error, permissionDenied, fetchedAt, reload } = useResource<
    Page<AuditRecord>
  >("/audit/records", query.queryParams);

  if (permissionDenied) {
    return <PermissionDeniedState capability="the audit trail" />;
  }

  const columns: Column<AuditRecord>[] = [
    {
      key: "created_at",
      header: "When",
      sortable: true,
      render: (row) => (
        <time dateTime={row.created_at} className="mono">
          {new Date(row.created_at).toLocaleString()}
        </time>
      ),
    },
    {
      key: "actor",
      header: "Actor",
      sortable: true,
      render: (row) => (
        <span className="stack" style={{ gap: 2 }}>
          <span>{row.actor_email ?? row.actor}</span>
          {row.actor_email ? <span className="muted mono">{row.actor}</span> : null}
        </span>
      ),
    },
    {
      key: "action",
      header: "Action",
      sortable: true,
      render: (row) => <StatusBadge value={row.action} tone="info" />,
    },
    {
      key: "result",
      header: "Result",
      sortable: true,
      render: (row) => <StatusBadge value={row.result} />,
    },
    {
      key: "target_type",
      header: "Target",
      render: (row) => (
        <span className="stack" style={{ gap: 2 }}>
          <span>{row.target_type.replace(/_/g, " ")}</span>
          {row.target_id ? (
            <span className="muted mono truncate">{row.target_id.slice(0, 12)}…</span>
          ) : null}
        </span>
      ),
    },
    {
      key: "reason",
      header: "Reason",
      secondary: true,
      render: (row) => row.reason ?? <span className="muted">—</span>,
    },
    {
      key: "change_summary",
      header: "Summary",
      secondary: true,
      render: (row) =>
        Object.keys(row.change_summary).length > 0 ? (
          <dl className="summary-pairs">
            {Object.entries(row.change_summary).map(([key, value]) => (
              <div key={key}>
                <dt>{key.replace(/_/g, " ")}</dt>
                <dd className="mono">{String(value)}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <span className="muted">—</span>
        ),
    },
    {
      key: "request_id",
      header: "Request",
      secondary: true,
      render: (row) =>
        row.request_id ? (
          <span className="mono truncate" title={row.request_id}>
            {row.request_id.slice(0, 8)}
          </span>
        ) : (
          <span className="muted">—</span>
        ),
    },
  ];

  return (
    <>
      <PageHeader
        title="Audit trail"
        description="Append-only record of privileged actions. Entries are never modified or deleted."
        actions={<FreshnessNote at={fetchedAt} />}
      />

      <Card>
        <FilterBar onClear={query.clearFilters} canClear={query.hasFilters}>
          <Field label="Action" htmlFor="filter-audit-action">
            <select
              id="filter-audit-action"
              value={query.filters.action ?? ""}
              onChange={(event) => query.setFilter("action", event.target.value)}
            >
              <option value="">All</option>
              {ACTIONS.map((value) => (
                <option key={value} value={value}>
                  {value.replace(/_/g, " ")}
                </option>
              ))}
            </select>
          </Field>

          <Field label="Result" htmlFor="filter-audit-result">
            <select
              id="filter-audit-result"
              value={query.filters.result ?? ""}
              onChange={(event) => query.setFilter("result", event.target.value)}
            >
              <option value="">All</option>
              {RESULTS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </Field>

          <Field label="Target ID" htmlFor="filter-audit-target">
            <input
              id="filter-audit-target"
              type="search"
              value={query.filters.target_id ?? ""}
              onChange={(event) => query.setFilter("target_id", event.target.value)}
            />
          </Field>
        </FilterBar>

        <DataTable
          caption="Audit records"
          columns={columns}
          page={data}
          rowKey={(row) => row.id}
          loading={loading}
          error={error}
          emptyTitle="No audit records match these filters"
          emptyDescription="Privileged actions are recorded here as they happen."
          sortState={{ sort: query.sort, order: query.order }}
          onSortChange={query.setSort}
          onOffsetChange={query.setOffset}
          onRetry={reload}
        />
      </Card>
    </>
  );
}
