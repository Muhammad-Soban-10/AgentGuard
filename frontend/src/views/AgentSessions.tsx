/**
 * Agent session trace (spec §6.2's required view; AG-T047-T050).
 *
 * Selecting a session shows the three things that together answer "what is
 * this agent actually allowed to do right now":
 *
 * 1. the session itself - who it is bound to, and when it expires;
 * 2. its delegation grants - the explicit authority someone handed it;
 * 3. its **effective scope**, recomputed server-side on every read.
 *
 * (3) is deliberately not derived in the browser from (2). Effective scope is
 * the intersection of user authority, agent capability, task scope, tool
 * policy and time - a calculation the backend owns (AG-T049), and one a
 * revoked grant or an expired session must change immediately. Recomputing it
 * here would be a second, divergent implementation of an authorization rule,
 * which §7.1 forbids ("no business-critical rule only in browser").
 */

import { useState } from "react";

import { useListQuery, useResource } from "../api/useResource";
import { DataTable } from "../ui/DataTable";
import type { Column, Page } from "../ui/DataTable";
import {
  Button,
  Card,
  EmptyState,
  FreshnessNote,
  Grid,
  PageHeader,
  PermissionDeniedState,
  StatusBadge,
} from "../ui/primitives";

interface AgentSession {
  id: string;
  agent_id: string;
  subject: string;
  task: string;
  purpose: string;
  status: string;
  expires_at: string;
  revoked_at: string | null;
  created_at: string;
}

interface DelegationGrant {
  id: string;
  session_id: string;
  actions: string[];
  resources: string[];
  data_classes: string[];
  valid_from: string;
  valid_until: string;
  status: string;
}

interface EffectiveScope {
  session_id: string;
  actions: string[];
}

export function AgentSessions() {
  const query = useListQuery([]);
  const sessions = useResource<Page<AgentSession>>("/agent-sessions", query.queryParams);
  const [selected, setSelected] = useState<AgentSession | null>(null);

  if (sessions.permissionDenied) {
    return <PermissionDeniedState capability="agent sessions" />;
  }

  const columns: Column<AgentSession>[] = [
    {
      key: "task",
      header: "Task",
      sortable: true,
      render: (row) => (
        <span className="stack" style={{ gap: 2 }}>
          <strong>{row.task}</strong>
          <span className="muted truncate">{row.purpose}</span>
        </span>
      ),
    },
    { key: "subject", header: "Bound to", sortable: true, render: (row) => row.subject },
    {
      key: "status",
      header: "Status",
      sortable: true,
      render: (row) => <StatusBadge value={row.status} />,
    },
    {
      key: "expires_at",
      header: "Expires",
      sortable: true,
      render: (row) => (
        <time dateTime={row.expires_at}>{new Date(row.expires_at).toLocaleString()}</time>
      ),
    },
    {
      key: "trace",
      header: "Trace",
      render: (row) => (
        <Button variant="ghost" onClick={() => setSelected(row)}>
          Open trace
        </Button>
      ),
    },
  ];

  return (
    <>
      <PageHeader
        title="Agent sessions"
        description="Identity-bound sessions, their delegated authority and current effective scope."
        actions={<FreshnessNote at={sessions.fetchedAt} />}
      />

      <Card>
        <DataTable
          caption="Agent sessions"
          columns={columns}
          page={sessions.data}
          rowKey={(row) => row.id}
          loading={sessions.loading}
          error={sessions.error}
          emptyTitle="No agent sessions issued"
          emptyDescription="A session is created when an application binds an agent to a task."
          sortState={{ sort: query.sort, order: query.order }}
          onSortChange={query.setSort}
          onOffsetChange={query.setOffset}
          onRetry={sessions.reload}
        />
      </Card>

      {new URLSearchParams(window.location.search).get("session") && !selected && <LinkedSession />}
      {selected ? (
        <SessionTrace session={selected} onClose={() => setSelected(null)} />
      ) : null}
    </>
  );
}

function SessionTrace({
  session,
  onClose,
}: {
  session: AgentSession;
  onClose: () => void;
}) {
  const grants = useResource<Page<DelegationGrant>>("/delegations", {
    session_id: session.id,
    limit: 50,
  });
  const scope = useResource<EffectiveScope>(`/agent-sessions/${session.id}/effective-scope`);

  return (
    <Card
      title={`Session trace · ${session.task}`}
      description={`Bound to ${session.subject} · agent ${session.agent_id.slice(0, 8)}`}
      actions={
        <Button variant="secondary" onClick={onClose}>
          Close
        </Button>
      }
    >
      <Grid min={260}>
        <div className="stack">
          <h3>Effective scope</h3>
          <p className="muted">
            Recomputed by the backend on every read, so a revoked grant or an expired session
            takes effect immediately.
          </p>
          {scope.loading ? <p className="muted">Calculating…</p> : null}
          {scope.data && scope.data.actions.length === 0 ? (
            <StatusBadge value="no permitted actions" tone="danger" />
          ) : null}
          <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>
            {(scope.data?.actions ?? []).map((action) => (
              <StatusBadge key={action} value={action} tone="success" />
            ))}
          </div>
        </div>

        <div className="stack">
          <h3>Session</h3>
          <dl className="detail-list">
            <dt>Status</dt>
            <dd>
              <StatusBadge value={session.status} />
            </dd>
            <dt>Issued</dt>
            <dd>{new Date(session.created_at).toLocaleString()}</dd>
            <dt>Expires</dt>
            <dd>{new Date(session.expires_at).toLocaleString()}</dd>
            <dt>Revoked</dt>
            <dd>
              {session.revoked_at ? new Date(session.revoked_at).toLocaleString() : "—"}
            </dd>
          </dl>
        </div>
      </Grid>

      <h3 style={{ marginTop: "var(--space-5)" }}>Delegation grants</h3>
      {grants.data && grants.data.items.length === 0 ? (
        <EmptyState
          title="No delegation grants"
          description="This session has been issued no explicit authority, so its effective scope is empty."
        />
      ) : (
        <ul className="grant-list">
          {(grants.data?.items ?? []).map((grant) => (
            <li key={grant.id}>
              <div className="spread">
                <span className="row" style={{ flexWrap: "wrap", gap: 4 }}>
                  {grant.actions.map((action) => (
                    <StatusBadge key={action} value={action} tone="info" />
                  ))}
                </span>
                <StatusBadge value={grant.status} />
              </div>
              <p className="muted">
                {grant.resources.length > 0 ? grant.resources.join(", ") : "any resource"} ·{" "}
                {grant.data_classes.length > 0
                  ? grant.data_classes.join(", ")
                  : "no data classes"}{" "}
                · valid until {new Date(grant.valid_until).toLocaleString()}
              </p>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function LinkedSession() {
  const id = new URLSearchParams(window.location.search).get("session");
  const session = useResource<AgentSession>("/agent-sessions/" + encodeURIComponent(id ?? ""));
  return session.data ? <SessionTrace session={session.data} onClose={() => window.location.assign("/sessions")} /> : null;
}
