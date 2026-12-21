/**
 * Output and data-loss alerts (spec §6.2's required view).
 *
 * Sourced from the investigation findings filtered to the `output_dlp`
 * category, rather than from a second, parallel store. That is deliberate: a
 * DLP detection *is* a finding, and giving it its own separate record would
 * mean two places to resolve, two places to export from and two possible
 * answers to "was this handled".
 *
 * The resolve/acknowledge/false-positive controls are the ones §6.3 lists as
 * supported actions, and each confirms its target and effect before acting
 * (§6.4's rule on high-impact actions).
 */

import { useState } from "react";

import { apiFetch, describeError } from "../api/client";
import { useListQuery, useResource } from "../api/useResource";
import { useAuth } from "../auth/AuthContext";
import { DataTable, FilterBar } from "../ui/DataTable";
import type { Column, Page } from "../ui/DataTable";
import {
  Button,
  Card,
  Field,
  FreshnessNote,
  PageHeader,
  PermissionDeniedState,
  StatusBadge,
} from "../ui/primitives";

interface Finding {
  id: string;
  created_at: string;
  category: string;
  severity: string;
  status: string;
  title: string;
  summary: string;
  confidence: number;
  reason_codes: string[];
  occurrence_count: number;
}

const SEVERITIES = ["critical", "high", "medium", "low", "info"];
const STATUSES = ["open", "acknowledged", "resolved", "false_positive"];

export function OutputDlp() {
  const { token, can } = useAuth();
  const query = useListQuery(["severity", "status"]);
  const findings = useResource<Page<Finding>>("/investigation/findings", {
    ...query.queryParams,
    category: "output_dlp",
  });
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  if (findings.permissionDenied) {
    return <PermissionDeniedState capability="output and data-loss findings" />;
  }

  const act = async (finding: Finding, action: "acknowledge" | "resolve" | "false-positive") => {
    if (!token) return;
    const verb =
      action === "false-positive" ? "mark as a false positive" : `${action} this finding`;
    // §6.4: a high-impact action confirms its target and its effect first.
    if (!window.confirm(`${finding.title}\n\nAre you sure you want to ${verb}?`)) return;

    setBusy(finding.id);
    setActionError(null);
    try {
      await apiFetch(`/investigation/findings/${finding.id}/${action}`, {
        token,
        method: "POST",
        body: { actor: "ui" },
      });
      findings.reload();
    } catch (error) {
      setActionError(describeError(error));
    } finally {
      setBusy(null);
    }
  };

  const columns: Column<Finding>[] = [
    {
      key: "created_at",
      header: "Detected",
      sortable: true,
      render: (row) => (
        <time dateTime={row.created_at}>{new Date(row.created_at).toLocaleString()}</time>
      ),
    },
    {
      key: "title",
      header: "Finding",
      render: (row) => (
        <span className="stack" style={{ gap: 2 }}>
          <strong>{row.title}</strong>
          <span className="muted">{row.summary}</span>
        </span>
      ),
    },
    {
      key: "severity",
      header: "Severity",
      sortable: true,
      render: (row) => <StatusBadge value={row.severity} />,
    },
    {
      key: "status",
      header: "Status",
      sortable: true,
      render: (row) => <StatusBadge value={row.status} />,
    },
    {
      key: "confidence",
      header: "Confidence",
      secondary: true,
      render: (row) => `${Math.round(row.confidence * 100)}%`,
    },
    {
      key: "occurrence_count",
      header: "Seen",
      secondary: true,
      render: (row) => `${row.occurrence_count}×`,
    },
    {
      key: "actions",
      header: "Actions",
      render: (row) =>
        can("read") && row.status !== "resolved" ? (
          <span className="row" style={{ gap: 4 }}>
            <Button
              variant="ghost"
              disabled={busy === row.id}
              onClick={() => void act(row, "acknowledge")}
            >
              Acknowledge
            </Button>
            <Button
              variant="ghost"
              disabled={busy === row.id}
              onClick={() => void act(row, "resolve")}
            >
              Resolve
            </Button>
            <Button
              variant="ghost"
              disabled={busy === row.id}
              onClick={() => void act(row, "false-positive")}
            >
              False positive
            </Button>
          </span>
        ) : (
          <span className="muted">—</span>
        ),
    },
  ];

  return (
    <>
      <PageHeader
        title="Output & data-loss"
        description="Secrets, PII and sensitive content detected in model output or tool results."
        actions={<FreshnessNote at={findings.fetchedAt} />}
      />

      <Card>
        {actionError ? (
          <p role="alert" className="secondary">
            {actionError}
          </p>
        ) : null}

        <FilterBar onClear={query.clearFilters} canClear={query.hasFilters}>
          <Field label="Severity" htmlFor="filter-dlp-severity">
            <select
              id="filter-dlp-severity"
              value={query.filters.severity ?? ""}
              onChange={(event) => query.setFilter("severity", event.target.value)}
            >
              <option value="">All</option>
              {SEVERITIES.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </Field>

          <Field label="Status" htmlFor="filter-dlp-status">
            <select
              id="filter-dlp-status"
              value={query.filters.status ?? ""}
              onChange={(event) => query.setFilter("status", event.target.value)}
            >
              <option value="">All</option>
              {STATUSES.map((value) => (
                <option key={value} value={value}>
                  {value.replace(/_/g, " ")}
                </option>
              ))}
            </select>
          </Field>
        </FilterBar>

        <DataTable
          caption="Output and data-loss findings"
          columns={columns}
          page={findings.data}
          rowKey={(row) => row.id}
          loading={findings.loading}
          error={findings.error}
          emptyTitle="No output or data-loss findings"
          emptyDescription="Detections appear here when the DLP scanner flags model output or a tool result."
          sortState={{ sort: query.sort, order: query.order }}
          onSortChange={query.setSort}
          onOffsetChange={query.setOffset}
          onRetry={findings.reload}
        />
      </Card>
    </>
  );
}
