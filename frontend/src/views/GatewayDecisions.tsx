/**
 * Live gateway decisions (spec §6.2's required view, backed by the
 * `/traces/events` surface).
 *
 * The list never requests payloads: a gateway event's payload is where prompt
 * and tool-argument content lives, and the API deliberately serves it only
 * from a separate, `audit_read`-gated endpoint that records the access as
 * evidence access. This view therefore shows identifiers, event type and
 * trust zone, and offers the payload as an explicit, clearly-labelled action
 * for users who hold that permission - rather than fetching evidence nobody
 * asked for.
 */

import { useState } from "react";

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

interface GatewayEvent {
  id: string;
  created_at: string;
  correlation_id: string;
  session_id: string;
  action_id: string;
  event_type: string;
  trust_zone: string | null;
}

const EVENT_TYPES = ["prompt", "context", "tool_call", "tool_result", "output"];
const FILTER_KEYS = ["correlation_id", "session_id", "event_type"];

export function GatewayDecisions() {
  const { can } = useAuth();
  const query = useListQuery(FILTER_KEYS);
  const { data, loading, error, permissionDenied, fetchedAt, reload } = useResource<
    Page<GatewayEvent>
  >("/traces/events", query.queryParams);
  const [inspecting, setInspecting] = useState<string | null>(null);

  if (permissionDenied) {
    return <PermissionDeniedState capability="gateway decisions" />;
  }

  const columns: Column<GatewayEvent>[] = [
    {
      key: "created_at",
      header: "Observed",
      sortable: true,
      render: (row) => (
        <time dateTime={row.created_at} className="mono">
          {new Date(row.created_at).toLocaleString()}
        </time>
      ),
    },
    {
      key: "event_type",
      header: "Event",
      sortable: true,
      render: (row) => <StatusBadge value={row.event_type} tone="info" />,
    },
    {
      key: "trust_zone",
      header: "Trust zone",
      render: (row) => <StatusBadge value={row.trust_zone ?? "unlabelled"} />,
    },
    {
      key: "correlation_id",
      header: "Correlation",
      secondary: true,
      render: (row) => <span className="mono truncate">{row.correlation_id}</span>,
    },
    {
      key: "session_id",
      header: "Session",
      secondary: true,
      render: (row) => <span className="mono truncate">{row.session_id}</span>,
    },
    {
      key: "payload",
      header: "Evidence",
      render: (row) =>
        can("audit_read") ? (
          <Button variant="ghost" onClick={() => setInspecting(row.id)}>
            View payload
          </Button>
        ) : (
          <span className="muted">restricted</span>
        ),
    },
  ];

  return (
    <>
      <PageHeader
        title="Gateway decisions"
        description="Every AI request, response and agent event the gateway observed."
        actions={<FreshnessNote at={fetchedAt} />}
      />

      <Card>
        <FilterBar onClear={query.clearFilters} canClear={query.hasFilters}>
          <Field label="Event type" htmlFor="filter-event-type">
            <select
              id="filter-event-type"
              value={query.filters.event_type ?? ""}
              onChange={(event) => query.setFilter("event_type", event.target.value)}
            >
              <option value="">All</option>
              {EVENT_TYPES.map((type) => (
                <option key={type} value={type}>
                  {type.replace(/_/g, " ")}
                </option>
              ))}
            </select>
          </Field>

          <Field label="Correlation ID" htmlFor="filter-correlation">
            <input
              id="filter-correlation"
              type="search"
              value={query.filters.correlation_id ?? ""}
              onChange={(event) => query.setFilter("correlation_id", event.target.value)}
            />
          </Field>

          <Field label="Session ID" htmlFor="filter-session">
            <input
              id="filter-session"
              type="search"
              value={query.filters.session_id ?? ""}
              onChange={(event) => query.setFilter("session_id", event.target.value)}
            />
          </Field>
        </FilterBar>

        <DataTable
          caption="Gateway events"
          columns={columns}
          page={data}
          rowKey={(row) => row.id}
          loading={loading}
          error={error}
          emptyTitle="No gateway events match these filters"
          emptyDescription="Events appear here as the gateway proxies AI traffic."
          sortState={{ sort: query.sort, order: query.order }}
          onSortChange={query.setSort}
          onOffsetChange={query.setOffset}
          onRetry={reload}
        />
      </Card>

      {inspecting ? (
        <PayloadInspector eventId={inspecting} onClose={() => setInspecting(null)} />
      ) : null}
    </>
  );
}

/**
 * Fetching one event's payload is a privileged, audited read. The panel says
 * so before it fetches, so a user knows their access is being recorded -
 * which is the honest way to present an audited action.
 */
function PayloadInspector({ eventId, onClose }: { eventId: string; onClose: () => void }) {
  const { data, loading, error } = useResource<{ payload: Record<string, unknown> }>(
    `/traces/events/${eventId}`,
  );

  return (
    <Card
      title="Event payload"
      description="Reading evidence is itself recorded in the audit trail."
      actions={
        <Button variant="secondary" onClick={onClose}>
          Close
        </Button>
      }
    >
      {loading ? <p className="muted">Loading payload…</p> : null}
      {error ? (
        <p role="alert" className="secondary">
          {error}
        </p>
      ) : null}
      {data ? <pre className="mono">{JSON.stringify(data.payload, null, 2)}</pre> : null}
    </Card>
  );
}
