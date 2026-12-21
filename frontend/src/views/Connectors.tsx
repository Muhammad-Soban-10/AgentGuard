/**
 * Connector administration (spec §5.6, §2.4).
 *
 * Shows each connector's §2.4 declaration - scope, requested permissions,
 * rate limit, data classes, collection mode, checkpoint strategy,
 * partial-failure behavior and revocation procedure - because a
 * data-protection officer needs to be able to answer "what can this thing
 * reach, and how do I turn it off" without reading its source.
 *
 * A sync reports its outcome in full, including partial failure: the count
 * that succeeded *and* the records that did not, which is the honest
 * rendering of §3's "partial failures MUST be visible".
 */

import { useState } from "react";

import { apiFetch, describeError } from "../api/client";
import { useResource } from "../api/useResource";
import { useAuth } from "../auth/AuthContext";
import {
  Button,
  Card,
  DegradedNotice,
  EmptyState,
  Grid,
  LoadingState,
  PageHeader,
  PermissionDeniedState,
  StatusBadge,
} from "../ui/primitives";

interface CapabilitySet {
  connector_id: string;
  display_name: string;
  scope: string[];
  requested_permissions: string[];
  rate_limit_per_minute: number | null;
  data_classes: string[];
  collection_mode: string;
  checkpoint_strategy: string;
  partial_failure_behavior: string;
  revocation_procedure: string;
  supports_actions: boolean;
}

interface SyncError {
  source_record_id: string | null;
  code: string;
  message: string;
}

interface SyncResult {
  processed_count: number;
  errors: SyncError[];
  checkpoint: string | null;
  provider_limitations: string[];
}

interface ConnectorHealth {
  state: string;
  checked_at: string;
  detail: string | null;
}

export function Connectors() {
  const { data, loading, error, permissionDenied } = useResource<string[]>("/connectors");

  if (permissionDenied) {
    return <PermissionDeniedState capability="connector administration" />;
  }

  return (
    <>
      {/* The header renders before the data resolves, so the page always has
          its `h1` landmark - a view whose heading appears only after a fetch
          is a moving target for assistive technology and for tests. */}
      <PageHeader
        title="Connectors"
        description="Declared capabilities, health and synchronization for every registered connector."
      />

      {loading && !data ? <LoadingState label="Loading connectors…" /> : null}
      {error ? <DegradedNotice message={error} /> : null}

      {data && data.length === 0 ? (
        <EmptyState
          title="No connectors registered"
          description="Connectors are registered in the backend's connector registry."
        />
      ) : null}

      <div className="stack">
        {(data ?? []).map((connectorId) => (
          <ConnectorCard key={connectorId} connectorId={connectorId} />
        ))}
      </div>
    </>
  );
}

function ConnectorCard({ connectorId }: { connectorId: string }) {
  const { token } = useAuth();
  const capabilities = useResource<CapabilitySet>(`/connectors/${connectorId}/capabilities`);
  const [health, setHealth] = useState<ConnectorHealth | null>(null);
  const [sync, setSync] = useState<SyncResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  // Points at the fixture catalog `docker-compose.yml` already serves, which
  // is what makes "check health" and "sync" usable straight from a clean
  // local stack with no external credentials.
  const settings = {
    base_url: "http://fixture-server:8081",
    catalog_path: "/mcp/tool_catalog_v1.json",
  };

  const run = async (action: "health" | "sync") => {
    if (!token) return;
    setBusy(true);
    setActionError(null);
    try {
      const result = await apiFetch<ConnectorHealth | SyncResult>(
        `/connectors/${connectorId}/${action}`,
        { token, method: "POST", body: { settings } },
      );
      if (action === "health") setHealth(result as ConnectorHealth);
      else setSync(result as SyncResult);
    } catch (error) {
      setActionError(describeError(error));
    } finally {
      setBusy(false);
    }
  };

  const declaration = capabilities.data;

  return (
    <Card
      title={declaration?.display_name ?? connectorId}
      description={connectorId}
      actions={
        <span className="row" style={{ gap: 6 }}>
          <Button variant="secondary" disabled={busy} onClick={() => void run("health")}>
            Check health
          </Button>
          <Button variant="primary" disabled={busy} onClick={() => void run("sync")}>
            Run sync
          </Button>
        </span>
      }
    >
      {actionError ? (
        <p role="alert" className="secondary">
          {actionError}
        </p>
      ) : null}

      {health ? (
        <p className="row">
          <StatusBadge value={health.state} />
          <span className="muted">
            checked {new Date(health.checked_at).toLocaleTimeString()}
            {health.detail ? ` · ${health.detail}` : ""}
          </span>
        </p>
      ) : null}

      {sync ? (
        <div className="stack" style={{ marginBottom: "var(--space-4)" }}>
          <p className="row">
            <StatusBadge
              value={sync.errors.length > 0 ? "partial" : "success"}
              tone={sync.errors.length > 0 ? "warning" : "success"}
            />
            <span>
              {sync.processed_count} record{sync.processed_count === 1 ? "" : "s"} processed
              {sync.errors.length > 0 ? `, ${sync.errors.length} rejected` : ""}
            </span>
          </p>
          {sync.errors.map((syncError, index) => (
            <DegradedNotice
              key={`${syncError.source_record_id ?? index}`}
              message={`${syncError.source_record_id ?? "unknown record"}: ${syncError.message}`}
            />
          ))}
          {sync.provider_limitations.map((limitation) => (
            <p key={limitation} className="muted">
              Provider limitation: {limitation}
            </p>
          ))}
        </div>
      ) : null}

      {declaration ? (
        <Grid min={200}>
          <Declaration label="Scope" values={declaration.scope} />
          <Declaration label="Requested permissions" values={declaration.requested_permissions} />
          <Declaration label="Data classes" values={declaration.data_classes} />
          <Declaration
            label="Collection mode"
            values={[declaration.collection_mode.replace(/_/g, " ")]}
          />
          <Declaration
            label="Checkpoint strategy"
            values={[declaration.checkpoint_strategy.replace(/_/g, " ")]}
          />
          <Declaration
            label="On partial failure"
            values={[declaration.partial_failure_behavior.replace(/_/g, " ")]}
          />
          <Declaration
            label="Rate limit"
            values={[
              declaration.rate_limit_per_minute === null
                ? "not rate limited"
                : `${declaration.rate_limit_per_minute}/min`,
            ]}
          />
          <Declaration
            label="Performs actions"
            values={[declaration.supports_actions ? "yes" : "no — read only"]}
          />
        </Grid>
      ) : null}

      {declaration ? (
        <div className="stack" style={{ marginTop: "var(--space-4)" }}>
          <h3>Revocation procedure</h3>
          <p className="secondary">{declaration.revocation_procedure}</p>
        </div>
      ) : null}
    </Card>
  );
}

function Declaration({ label, values }: { label: string; values: string[] }) {
  return (
    <div className="stack" style={{ gap: 4 }}>
      <span className="muted" style={{ fontSize: "var(--text-xs)", textTransform: "uppercase" }}>
        {label}
      </span>
      <span className="row" style={{ flexWrap: "wrap", gap: 4 }}>
        {values.length > 0 ? (
          values.map((value) => <StatusBadge key={value} value={value} tone="neutral" />)
        ) : (
          <span className="muted">none</span>
        )}
      </span>
    </div>
  );
}
