/**
 * MCP server and tool trust registry (spec §6.2's required view).
 *
 * The backend has had this data since AG-T017/AG-T018 and the trust-change
 * machinery since AG-T051-T053, but there was no view for any of it. This
 * page pairs the two registries that have to be read together: a tool's risk
 * is only interpretable next to the trust state of the server that offers it.
 *
 * The "unowned components cannot receive production trust" rule from UC-01 is
 * surfaced rather than left implicit: a server or tool with a trusted state
 * but no owner is flagged, because that combination is precisely the
 * governance gap the registry exists to catch.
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

interface McpServer {
  id: string;
  name: string;
  endpoint_reference: string;
  transport: string;
  owner: string | null;
  trust_state: string;
  created_at: string;
}

interface ToolEntry {
  id: string;
  name: string;
  mcp_server_id: string | null;
  schema_digest: string;
  side_effect_class: string;
  risk_default: string;
  capability_tags: string[];
}

const TRUST_STATES = ["trusted", "untrusted", "degraded", "quarantined", "revoked"];
const SIDE_EFFECT_CLASSES = ["read_only", "write", "high_risk", "destructive"];

function hasOwnershipGap(server: McpServer): boolean {
  return server.trust_state === "trusted" && !server.owner?.trim();
}

export function McpTrust() {
  const serverQuery = useListQuery(["trust_state"]);
  const servers = useResource<Page<McpServer>>(
    "/registry/mcp-servers",
    serverQuery.queryParams,
  );
  const toolQuery = useListQuery(["side_effect_class"]);
  const tools = useResource<Page<ToolEntry>>("/registry/tools", toolQuery.queryParams);

  if (servers.permissionDenied) {
    return <PermissionDeniedState capability="the MCP and tool trust registry" />;
  }

  const gaps = (servers.data?.items ?? []).filter(hasOwnershipGap).length;

  const serverColumns: Column<McpServer>[] = [
    {
      key: "name",
      header: "Server",
      sortable: true,
      render: (row) => (
        <span className="stack" style={{ gap: 2 }}>
          <strong>{row.name}</strong>
          <span className="muted mono truncate">{row.endpoint_reference}</span>
        </span>
      ),
    },
    {
      key: "transport",
      header: "Transport",
      render: (row) => <StatusBadge value={row.transport} tone="neutral" />,
    },
    {
      key: "trust_state",
      header: "Trust",
      sortable: true,
      render: (row) => <StatusBadge value={row.trust_state} />,
    },
    {
      key: "owner",
      header: "Owner",
      render: (row) =>
        row.owner?.trim() ? (
          row.owner
        ) : (
          <StatusBadge value="unassigned" tone="danger" label="unassigned" />
        ),
    },
  ];

  const toolColumns: Column<ToolEntry>[] = [
    { key: "name", header: "Tool", sortable: true, render: (row) => <strong>{row.name}</strong> },
    {
      key: "side_effect_class",
      header: "Side effect",
      sortable: true,
      render: (row) => (
        <StatusBadge
          value={row.side_effect_class}
          tone={
            row.side_effect_class === "read_only"
              ? "success"
              : row.side_effect_class === "write"
                ? "warning"
                : "danger"
          }
        />
      ),
    },
    {
      key: "risk_default",
      header: "Default risk",
      render: (row) => <StatusBadge value={row.risk_default} />,
    },
    {
      key: "schema_digest",
      header: "Schema digest",
      secondary: true,
      render: (row) => (
        <span className="mono truncate" title={row.schema_digest}>
          {row.schema_digest.slice(0, 12)}…
        </span>
      ),
    },
    {
      key: "capability_tags",
      header: "Capabilities",
      secondary: true,
      render: (row) =>
        row.capability_tags.length > 0 ? (
          <span className="row" style={{ flexWrap: "wrap", gap: 4 }}>
            {row.capability_tags.map((tag) => (
              <StatusBadge key={tag} value={tag} tone="neutral" />
            ))}
          </span>
        ) : (
          <span className="muted">none</span>
        ),
    },
  ];

  return (
    <>
      <PageHeader
        title="MCP & tool trust"
        description="Registered MCP servers, their tools, and the trust state governing each."
        actions={<FreshnessNote at={servers.fetchedAt} />}
      />

      <div className="stack">
        <Card
          title="MCP servers"
          description={
            gaps > 0
              ? `${gaps} trusted server${gaps === 1 ? "" : "s"} on this page has no accountable owner.`
              : "Every trusted server on this page has an accountable owner."
          }
        >
          <FilterBar onClear={serverQuery.clearFilters} canClear={serverQuery.hasFilters}>
            <Field label="Trust state" htmlFor="filter-server-trust">
              <select
                id="filter-server-trust"
                value={serverQuery.filters.trust_state ?? ""}
                onChange={(event) => serverQuery.setFilter("trust_state", event.target.value)}
              >
                <option value="">All</option>
                {TRUST_STATES.map((state) => (
                  <option key={state} value={state}>
                    {state}
                  </option>
                ))}
              </select>
            </Field>
          </FilterBar>

          <DataTable
            caption="MCP servers"
            columns={serverColumns}
            page={servers.data}
            rowKey={(row) => row.id}
            loading={servers.loading}
            error={servers.error}
            emptyTitle="No MCP servers registered"
            emptyDescription="Register a server, or import one, to govern the tools it offers."
            sortState={{ sort: serverQuery.sort, order: serverQuery.order }}
            onSortChange={serverQuery.setSort}
            onOffsetChange={serverQuery.setOffset}
            onRetry={servers.reload}
          />
        </Card>

        <Card
          title="Tools"
          description="Only the schema digest is stored - never the tool schema's contents."
        >
          <FilterBar onClear={toolQuery.clearFilters} canClear={toolQuery.hasFilters}>
            <Field label="Side-effect class" htmlFor="filter-tool-side-effect">
              <select
                id="filter-tool-side-effect"
                value={toolQuery.filters.side_effect_class ?? ""}
                onChange={(event) =>
                  toolQuery.setFilter("side_effect_class", event.target.value)
                }
              >
                <option value="">All</option>
                {SIDE_EFFECT_CLASSES.map((value) => (
                  <option key={value} value={value}>
                    {value.replace(/_/g, " ")}
                  </option>
                ))}
              </select>
            </Field>
          </FilterBar>

          <DataTable
            caption="Registered tools"
            columns={toolColumns}
            page={tools.data}
            rowKey={(row) => row.id}
            loading={tools.loading}
            error={tools.error}
            emptyTitle="No tools registered"
            emptyDescription="Tools appear here once an MCP catalog is imported or registered."
            sortState={{ sort: toolQuery.sort, order: toolQuery.order }}
            onSortChange={toolQuery.setSort}
            onOffsetChange={toolQuery.setOffset}
            onRetry={tools.reload}
          />
        </Card>
      </div>
    </>
  );
}
