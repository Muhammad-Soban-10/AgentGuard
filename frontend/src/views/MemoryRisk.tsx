/**
 * Memory and multi-agent risk view (spec §6.2's required view;
 * AG-T061-T065).
 *
 * Three things a reviewer needs in one place:
 *
 * - **Compartments** - the task partitions memory is divided into. A
 *   compartment is the unit cross-task isolation is enforced against.
 * - **Provenance** - every read and write against a compartment, with its
 *   contamination verdict. Content is never shown, only its digest: the API
 *   does not return memory content, and this view could not display it even
 *   if it wanted to.
 * - **Agent-to-agent messages** - who told what to whom, which is where
 *   multi-agent contamination actually propagates.
 */

import { useState } from "react";

import { useListQuery, useResource } from "../api/useResource";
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

interface Compartment {
  id: string;
  memory_store_registry_entry_id: string;
  tier: string;
  task_id: string;
  owner: string;
  name: string;
  created_at: string;
}

interface ProvenanceRecord {
  id: string;
  created_at: string;
  operation: string;
  agent_id: string;
  purpose: string;
  content_digest: string;
  quarantined: boolean;
  reason_codes: string[];
}

interface AgentMessage {
  id: string;
  sender_agent_id: string;
  receiver_agent_id: string;
  task_id: string;
  data_classes: string[];
  sent_at: string;
}

export function MemoryRisk() {
  const compartmentQuery = useListQuery(["task_id"]);
  const compartments = useResource<Page<Compartment>>(
    "/memory-security/compartments",
    compartmentQuery.queryParams,
  );
  const messageQuery = useListQuery(["task_id"]);
  const messages = useResource<Page<AgentMessage>>(
    "/memory-security/messages",
    messageQuery.queryParams,
  );
  const [selected, setSelected] = useState<Compartment | null>(null);

  if (compartments.permissionDenied) {
    return <PermissionDeniedState capability="memory and multi-agent security" />;
  }

  const compartmentColumns: Column<Compartment>[] = [
    {
      key: "name",
      header: "Compartment",
      sortable: true,
      render: (row) => <strong>{row.name}</strong>,
    },
    {
      key: "tier",
      header: "Tier",
      sortable: true,
      render: (row) => <StatusBadge value={row.tier} tone="info" />,
    },
    {
      key: "task_id",
      header: "Task partition",
      sortable: true,
      render: (row) => <span className="mono">{row.task_id}</span>,
    },
    { key: "owner", header: "Owner", render: (row) => row.owner },
    {
      key: "provenance",
      header: "History",
      render: (row) => (
        <Button variant="ghost" onClick={() => setSelected(row)}>
          View provenance
        </Button>
      ),
    },
  ];

  const messageColumns: Column<AgentMessage>[] = [
    {
      key: "sent_at",
      header: "Sent",
      sortable: true,
      render: (row) => (
        <time dateTime={row.sent_at}>{new Date(row.sent_at).toLocaleString()}</time>
      ),
    },
    {
      key: "sender_agent_id",
      header: "From",
      render: (row) => <span className="mono">{row.sender_agent_id.slice(0, 8)}</span>,
    },
    {
      key: "receiver_agent_id",
      header: "To",
      render: (row) => <span className="mono">{row.receiver_agent_id.slice(0, 8)}</span>,
    },
    {
      key: "task_id",
      header: "Task",
      render: (row) => <span className="mono">{row.task_id}</span>,
    },
    {
      key: "data_classes",
      header: "Data classes",
      secondary: true,
      render: (row) =>
        row.data_classes.length > 0 ? (
          <span className="row" style={{ flexWrap: "wrap", gap: 4 }}>
            {row.data_classes.map((value) => (
              <StatusBadge key={value} value={value} tone="warning" />
            ))}
          </span>
        ) : (
          <span className="muted">none declared</span>
        ),
    },
  ];

  return (
    <>
      <PageHeader
        title="Memory & multi-agent risk"
        description="Compartments, contamination verdicts and traceable agent-to-agent messages."
        actions={<FreshnessNote at={compartments.fetchedAt} />}
      />

      <div className="stack">
        <Card
          title="Memory compartments"
          description="Cross-task and cross-organization access outside a compartment is refused and audited."
        >
          <FilterBar
            onClear={compartmentQuery.clearFilters}
            canClear={compartmentQuery.hasFilters}
          >
            <Field label="Task partition" htmlFor="filter-memory-task">
              <input
                id="filter-memory-task"
                type="search"
                value={compartmentQuery.filters.task_id ?? ""}
                onChange={(event) => compartmentQuery.setFilter("task_id", event.target.value)}
              />
            </Field>
          </FilterBar>

          <DataTable
            caption="Memory compartments"
            columns={compartmentColumns}
            page={compartments.data}
            rowKey={(row) => row.id}
            loading={compartments.loading}
            error={compartments.error}
            emptyTitle="No memory compartments"
            emptyDescription="Compartments partition a registered memory store by task."
            sortState={{ sort: compartmentQuery.sort, order: compartmentQuery.order }}
            onSortChange={compartmentQuery.setSort}
            onOffsetChange={compartmentQuery.setOffset}
            onRetry={compartments.reload}
          />
        </Card>

        {selected ? (
          <CompartmentProvenance compartment={selected} onClose={() => setSelected(null)} />
        ) : null}

        <Card
          title="Agent-to-agent messages"
          description="Identity-bound message events between agents working the same task."
        >
          <DataTable
            caption="Agent messages"
            columns={messageColumns}
            page={messages.data}
            rowKey={(row) => row.id}
            loading={messages.loading}
            error={messages.error}
            emptyTitle="No agent messages recorded"
            sortState={{ sort: messageQuery.sort, order: messageQuery.order }}
            onSortChange={messageQuery.setSort}
            onOffsetChange={messageQuery.setOffset}
            onRetry={messages.reload}
          />
        </Card>
      </div>
    </>
  );
}

function CompartmentProvenance({
  compartment,
  onClose,
}: {
  compartment: Compartment;
  onClose: () => void;
}) {
  const query = useListQuery([]);
  const provenance = useResource<Page<ProvenanceRecord>>(
    `/memory-security/compartments/${compartment.id}/provenance`,
    query.queryParams,
  );

  const columns: Column<ProvenanceRecord>[] = [
    {
      key: "created_at",
      header: "When",
      render: (row) => (
        <time dateTime={row.created_at}>{new Date(row.created_at).toLocaleString()}</time>
      ),
    },
    {
      key: "operation",
      header: "Operation",
      render: (row) => (
        <StatusBadge value={row.operation} tone={row.operation === "write" ? "warning" : "info"} />
      ),
    },
    {
      key: "quarantined",
      header: "Verdict",
      render: (row) =>
        row.quarantined ? (
          <StatusBadge value="quarantined" tone="danger" />
        ) : (
          <StatusBadge value="allowed" tone="success" />
        ),
    },
    {
      key: "content_digest",
      header: "Content digest",
      secondary: true,
      render: (row) => (
        <span className="mono truncate" title={row.content_digest}>
          {row.content_digest.slice(0, 12)}…
        </span>
      ),
    },
    {
      key: "reason_codes",
      header: "Reasons",
      secondary: true,
      render: (row) =>
        row.reason_codes.length > 0 ? row.reason_codes.join(", ") : <span className="muted">—</span>,
    },
  ];

  return (
    <Card
      title={`Provenance · ${compartment.name}`}
      description="Content is hashed and scanned, never stored or returned."
      actions={
        <Button variant="secondary" onClick={onClose}>
          Close
        </Button>
      }
    >
      <DataTable
        caption="Memory provenance"
        columns={columns}
        page={provenance.data}
        rowKey={(row) => row.id}
        loading={provenance.loading}
        error={provenance.error}
        emptyTitle="No reads or writes recorded for this compartment"
        onOffsetChange={query.setOffset}
        onRetry={provenance.reload}
      />
    </Card>
  );
}
