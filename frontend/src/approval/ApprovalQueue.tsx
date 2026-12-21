import { useEffect, useState } from "react";

import { useAuth } from "../auth/AuthContext";
import {
  ApprovalApiError,
  approveApprovalRequest,
  denyApprovalRequest,
  fetchApprovalQueue,
  submitApprovalRequest,
} from "./api";
import type { ApprovalRequestRead } from "./types";

function parseJsonObject(text: string): Record<string, unknown> {
  if (text.trim().length === 0) {
    return {};
  }
  const parsed = JSON.parse(text) as unknown;
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error("must be a JSON object");
  }
  return parsed as Record<string, unknown>;
}

function parseCommaList(text: string): string[] {
  return text
    .split(",")
    .map((value) => value.trim())
    .filter((value) => value.length > 0);
}

/** AG-T070's "submit an approval-eligible action" half: re-runs the real
 * authorize_tool_action pipeline server-side and only queues a change
 * preview when that decision's action is `approval` - the caller cannot
 * fabricate a queue entry for a decision that was actually allow/block/
 * modify/sandbox (backend/app/api/v1/approval.py's `create_approval`). */
function SubmitPanel({ onSubmitted }: { onSubmitted: () => void }) {
  const { token } = useAuth();
  const [correlationId, setCorrelationId] = useState("");
  const [subject, setSubject] = useState("");
  const [agentId, setAgentId] = useState("");
  const [sessionId, setSessionId] = useState("");
  const [toolRegistryEntryId, setToolRegistryEntryId] = useState("");
  const [target, setTarget] = useState("");
  const [argumentsText, setArgumentsText] = useState("{}");
  const [dataClassesText, setDataClassesText] = useState("");
  const [requestedBy, setRequestedBy] = useState("");
  const [submitted, setSubmitted] = useState<ApprovalRequestRead | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const canSubmit =
    correlationId.trim().length > 0 &&
    subject.trim().length > 0 &&
    agentId.trim().length > 0 &&
    sessionId.trim().length > 0 &&
    toolRegistryEntryId.trim().length > 0 &&
    target.trim().length > 0 &&
    requestedBy.trim().length > 0;

  const submit = async () => {
    if (!token || !canSubmit) {
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const result = await submitApprovalRequest(
        {
          correlation_id: correlationId,
          subject,
          agent_id: agentId,
          session_id: sessionId,
          tool_registry_entry_id: toolRegistryEntryId,
          target,
          arguments: parseJsonObject(argumentsText),
          data_classes: parseCommaList(dataClassesText),
          requested_by: requestedBy,
        },
        token,
      );
      setSubmitted(result);
      onSubmitted();
    } catch (err) {
      setSubmitted(null);
      setError(
        err instanceof ApprovalApiError
          ? err.message
          : err instanceof Error
            ? `invalid arguments JSON: ${err.message}`
            : "submit request failed",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="approval-panel">
      <h2>Submit for approval</h2>
      <form
        className="approval-form"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <label>
          Correlation id
          <input
            type="text"
            value={correlationId}
            onChange={(event) => setCorrelationId(event.target.value)}
          />
        </label>
        <label>
          Subject
          <input type="text" value={subject} onChange={(event) => setSubject(event.target.value)} />
        </label>
        <label>
          Agent id
          <input type="text" value={agentId} onChange={(event) => setAgentId(event.target.value)} />
        </label>
        <label>
          Session id
          <input
            type="text"
            value={sessionId}
            onChange={(event) => setSessionId(event.target.value)}
          />
        </label>
        <label>
          Tool registry entry id
          <input
            type="text"
            value={toolRegistryEntryId}
            onChange={(event) => setToolRegistryEntryId(event.target.value)}
          />
        </label>
        <label>
          Target
          <input type="text" value={target} onChange={(event) => setTarget(event.target.value)} />
        </label>
        <label>
          Arguments (JSON)
          <textarea
            value={argumentsText}
            onChange={(event) => setArgumentsText(event.target.value)}
          />
        </label>
        <label>
          Data classes (comma-separated)
          <input
            type="text"
            value={dataClassesText}
            onChange={(event) => setDataClassesText(event.target.value)}
          />
        </label>
        <label>
          Requested by
          <input
            type="text"
            value={requestedBy}
            onChange={(event) => setRequestedBy(event.target.value)}
          />
        </label>
        <button type="submit" disabled={submitting || !canSubmit}>
          Submit for approval
        </button>
      </form>

      {submitting && <p role="status">Submitting…</p>}
      {error && <p role="alert">{error}</p>}
      {submitted && (
        <p role="status">{`Queued approval request ${submitted.id} (status: ${submitted.status}).`}</p>
      )}
    </section>
  );
}

/** AG-T070's "approval queue and change preview" half: lists every pending
 * request (`GET /approvals`, gated to `Permission.APPROVAL`) and, for the
 * selected one, shows the exact requested tool, target, arguments digest
 * and risk summary an approver needs before deciding - then lets them
 * approve or deny, which re-fetches the queue so a resolved request drops
 * out immediately. */
function QueuePanel({ refreshToken }: { refreshToken: number }) {
  const { token, identity } = useAuth();
  const [queue, setQueue] = useState<ApprovalRequestRead[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const approver = identity?.subject ?? "";
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [decisionMessage, setDecisionMessage] = useState<string | null>(null);

  // Manual reload, used by the "Refresh queue" button and by `resolve()`
  // below after an approve/deny decision - both are event handlers, not the
  // mount/refresh effect, so setting state synchronously here (for a visible
  // "Loading…" indicator) is fine.
  const loadQueue = async () => {
    if (!token) {
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const result = await fetchApprovalQueue(token);
      setQueue(result);
    } catch (err) {
      setError(err instanceof ApprovalApiError ? err.message : "failed to load approval queue");
    } finally {
      setLoading(false);
    }
  };

  // Loads on mount, whenever the token changes, and whenever a submission
  // elsewhere bumps `refreshToken` - so a freshly-submitted approval-eligible
  // request appears in the queue without a manual refresh click. State is
  // only set from inside the .then()/.catch() callbacks (never synchronously
  // in the effect body), the same pattern RegistryInventory's fetch effect
  // uses, to avoid the cascading-render pitfall of setting state directly
  // within an effect.
  useEffect(() => {
    if (!token) {
      return;
    }
    let cancelled = false;
    fetchApprovalQueue(token)
      .then((result) => {
        if (!cancelled) {
          setQueue(result);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof ApprovalApiError ? err.message : "failed to load approval queue");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [token, refreshToken]);

  const selected = queue.find((row) => row.id === selectedId) ?? null;

  const resolve = async (decision: "approve" | "deny") => {
    if (!token || !selectedId || approver.trim().length === 0) {
      return;
    }
    setError(null);
    setDecisionMessage(null);
    try {
      const resolver = decision === "approve" ? approveApprovalRequest : denyApprovalRequest;
      const result = await resolver(selectedId, { approver }, token);
      setDecisionMessage(`Request ${result.id} ${result.status} by ${result.resolved_by ?? "?"}.`);
      setSelectedId(null);
      await loadQueue();
    } catch (err) {
      setError(err instanceof ApprovalApiError ? err.message : `${decision} request failed`);
    }
  };

  return (
    <section className="approval-panel">
      <h2>Approval queue</h2>
      <button type="button" onClick={() => void loadQueue()} disabled={loading}>
        {loading ? "Loading…" : "Refresh queue"}
      </button>

      {error && <p role="alert">{error}</p>}
      {decisionMessage && <p role="status">{decisionMessage}</p>}

      {queue.length === 0 ? (
        <p>No pending approval requests.</p>
      ) : (
        <ul className="approval-queue-list">
          {queue.map((row) => (
            <li key={row.id}>
              <button
                type="button"
                className={row.id === selectedId ? "approval-row active" : "approval-row"}
                onClick={() => setSelectedId(row.id)}
              >
                {`${row.target} — requested by ${row.requested_by} (${row.status})`}
              </button>
            </li>
          ))}
        </ul>
      )}

      {selected && (
        <div className="approval-preview">
          <h3>Change preview</h3>
          <ul>
            <li>{`Tool registry entry: ${selected.tool_registry_entry_id}`}</li>
            <li>{`Target: ${selected.target}`}</li>
            <li>{`Arguments digest: ${selected.arguments_digest}`}</li>
            <li>{`Requested by: ${selected.requested_by}`}</li>
            <li>
              {"reason_codes" in selected.risk_summary &&
              Array.isArray(selected.risk_summary.reason_codes)
                ? `Risk reason codes: ${(selected.risk_summary.reason_codes as string[]).join(", ")}`
                : "No risk reason codes recorded."}
            </li>
            <li>
              Approver scope: any principal holding the approval permission (not every
              read-permitted caller may browse or resolve this queue).
            </li>
          </ul>

          <p>Approving as {identity?.email ?? approver}</p>
          <div className="approval-decision-buttons">
            <button
              type="button"
              disabled={approver.trim().length === 0}
              onClick={() => void resolve("approve")}
            >
              Approve
            </button>
            <button
              type="button"
              disabled={approver.trim().length === 0}
              onClick={() => void resolve("deny")}
            >
              Deny
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

export function ApprovalQueue() {
  const [refreshToken, setRefreshToken] = useState(0);

  return (
    <div className="approval">
      <SubmitPanel onSubmitted={() => setRefreshToken((value) => value + 1)} />
      <QueuePanel refreshToken={refreshToken} />
    </div>
  );
}
