import { useState } from "react";

import { useAuth } from "../auth/AuthContext";
import {
  createToolRiskProfile,
  evaluateToolAuthorization,
  evaluateToolChangeAlert,
  ToolAuthorizationApiError,
} from "./api";
import { OBLIGATIONS, TARGET_CLASSES } from "./types";
import type {
  Obligation,
  TargetClass,
  ToolAuthorizationOutcome,
  ToolChangeAlert,
  ToolRiskProfileRead,
} from "./types";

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

/** The "decision viewer" / "blocked and approved examples" evidence: submits
 * one tool-call attempt against the real policy pipeline (AG-T055-T058) and
 * renders the full canonicalized-request/classification/decision/
 * explanation trace the backend returns. */
function EvaluatePanel() {
  const { token } = useAuth();
  const [correlationId, setCorrelationId] = useState("");
  const [subject, setSubject] = useState("");
  const [agentId, setAgentId] = useState("");
  const [sessionId, setSessionId] = useState("");
  const [toolRegistryEntryId, setToolRegistryEntryId] = useState("");
  const [target, setTarget] = useState("");
  const [argumentsText, setArgumentsText] = useState("{}");
  const [dataClassesText, setDataClassesText] = useState("");
  const [outcome, setOutcome] = useState<ToolAuthorizationOutcome | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const canSubmit =
    correlationId.trim().length > 0 &&
    subject.trim().length > 0 &&
    agentId.trim().length > 0 &&
    sessionId.trim().length > 0 &&
    toolRegistryEntryId.trim().length > 0 &&
    target.trim().length > 0;

  const runEvaluation = async () => {
    if (!token || !canSubmit) {
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const result = await evaluateToolAuthorization(
        {
          correlation_id: correlationId,
          subject,
          agent_id: agentId,
          session_id: sessionId,
          tool_registry_entry_id: toolRegistryEntryId,
          target,
          arguments: parseJsonObject(argumentsText),
          data_classes: parseCommaList(dataClassesText),
        },
        token,
      );
      setOutcome(result);
    } catch (err) {
      setOutcome(null);
      setError(
        err instanceof ToolAuthorizationApiError
          ? err.message
          : err instanceof Error
            ? `invalid arguments JSON: ${err.message}`
            : "evaluate request failed",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="tool-auth-panel">
      <h2>Decision viewer</h2>
      <form
        className="tool-auth-form"
        onSubmit={(event) => {
          event.preventDefault();
          void runEvaluation();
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
        <button type="submit" disabled={submitting || !canSubmit}>
          Evaluate
        </button>
      </form>

      {submitting && <p role="status">Evaluating…</p>}
      {error && <p role="alert">{error}</p>}

      {outcome && (
        <div className="tool-auth-outcome">
          <p className={`decision-action action-${outcome.decision.action}`}>
            {`Decision: ${outcome.decision.action} (policy v${outcome.decision.policy_version})`}
          </p>

          <section>
            <h3>Reason codes</h3>
            <ul>
              {outcome.human_reasons.map((reason, index) => (
                <li key={index}>{reason}</li>
              ))}
            </ul>
          </section>

          <section>
            <h3>Obligations</h3>
            {outcome.obligations.length === 0 ? (
              <p>No obligations attached.</p>
            ) : (
              <ul>
                {outcome.obligations.map((obligation) => (
                  <li key={obligation}>{obligation}</li>
                ))}
              </ul>
            )}
          </section>

          <section>
            <h3>Classification</h3>
            <ul>
              <li>{`Contains sensitive value: ${outcome.classification.contains_sensitive_value ? "yes" : "no"}`}</li>
              <li>{`External destination: ${outcome.classification.external_destination ? "yes" : "no"}`}</li>
              <li>
                {outcome.classification.impact_indicators.length > 0
                  ? `Impact indicators: ${outcome.classification.impact_indicators.join(", ")}`
                  : "No impact indicators."}
              </li>
            </ul>
          </section>

          <section>
            <h3>Canonical request</h3>
            <ul>
              <li>{`Arguments digest: ${outcome.request.arguments_digest}`}</li>
              <li>
                {outcome.request.data_classes.length > 0
                  ? `Data classes: ${outcome.request.data_classes.join(", ")}`
                  : "No data classes declared."}
              </li>
            </ul>
          </section>
        </div>
      )}
    </section>
  );
}

/** AG-T054 evidence: registers a tool's risk metadata (target class, data
 * classes it touches, reversibility, default obligations) so future
 * evaluations of that tool stop falling back to the conservative
 * unprofiled-tool default. */
function RiskProfilePanel() {
  const { token } = useAuth();
  const [toolRegistryEntryId, setToolRegistryEntryId] = useState("");
  const [targetClass, setTargetClass] = useState<TargetClass>("other");
  const [dataClassesText, setDataClassesText] = useState("");
  const [reversible, setReversible] = useState(false);
  const [defaultObligations, setDefaultObligations] = useState<Obligation[]>([]);
  const [profile, setProfile] = useState<ToolRiskProfileRead | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const toggleObligation = (obligation: Obligation) =>
    setDefaultObligations((prev) =>
      prev.includes(obligation)
        ? prev.filter((value) => value !== obligation)
        : [...prev, obligation],
    );

  const canSubmit = toolRegistryEntryId.trim().length > 0;

  const saveProfile = async () => {
    if (!token || !canSubmit) {
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const result = await createToolRiskProfile(
        {
          tool_registry_entry_id: toolRegistryEntryId,
          target_class: targetClass,
          data_classes_accessed: parseCommaList(dataClassesText),
          reversible,
          default_obligations: defaultObligations,
        },
        token,
      );
      setProfile(result);
    } catch (err) {
      setProfile(null);
      setError(
        err instanceof ToolAuthorizationApiError ? err.message : "risk profile request failed",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="tool-auth-panel">
      <h2>Tool risk profile</h2>
      <form
        className="tool-auth-form"
        onSubmit={(event) => {
          event.preventDefault();
          void saveProfile();
        }}
      >
        <label>
          Tool registry entry id
          <input
            type="text"
            value={toolRegistryEntryId}
            onChange={(event) => setToolRegistryEntryId(event.target.value)}
          />
        </label>
        <label>
          Target class
          <select
            value={targetClass}
            onChange={(event) => setTargetClass(event.target.value as TargetClass)}
          >
            {TARGET_CLASSES.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
        <label>
          Data classes accessed (comma-separated)
          <input
            type="text"
            value={dataClassesText}
            onChange={(event) => setDataClassesText(event.target.value)}
          />
        </label>
        <label>
          Reversible
          <input
            type="checkbox"
            checked={reversible}
            onChange={(event) => setReversible(event.target.checked)}
          />
        </label>
        <fieldset>
          <legend>Default obligations</legend>
          {OBLIGATIONS.map((obligation) => (
            <label key={obligation}>
              <input
                type="checkbox"
                checked={defaultObligations.includes(obligation)}
                onChange={() => toggleObligation(obligation)}
              />
              {obligation}
            </label>
          ))}
        </fieldset>
        <button type="submit" disabled={submitting || !canSubmit}>
          Save risk profile
        </button>
      </form>

      {submitting && <p role="status">Saving…</p>}
      {error && <p role="alert">{error}</p>}
      {profile && (
        <p role="status">{`Saved risk profile ${profile.id} for tool ${profile.tool_registry_entry_id}.`}</p>
      )}
    </section>
  );
}

/** AG-T052-T053 evidence: the "trust diffs" panel - submits a fresh
 * schema/description observation for a tool and reports whether it changed
 * and, if the tool has an owning MCP server, whether that server's trust
 * was downgraded as a result. */
function ChangeAlertPanel() {
  const { token } = useAuth();
  const [toolRegistryEntryId, setToolRegistryEntryId] = useState("");
  const [mcpServerId, setMcpServerId] = useState("");
  const [schemaText, setSchemaText] = useState('{"type": "object"}');
  const [description, setDescription] = useState("");
  const [changedBy, setChangedBy] = useState("");
  const [alert, setAlert] = useState<ToolChangeAlert | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const canSubmit = toolRegistryEntryId.trim().length > 0 && changedBy.trim().length > 0;

  const submitAlert = async () => {
    if (!token || !canSubmit) {
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const result = await evaluateToolChangeAlert(
        {
          tool_registry_entry_id: toolRegistryEntryId,
          mcp_server_id: mcpServerId.trim() || undefined,
          schema: parseJsonObject(schemaText),
          description: description.trim() || undefined,
          changed_by: changedBy,
        },
        token,
      );
      setAlert(result);
    } catch (err) {
      setAlert(null);
      setError(
        err instanceof ToolAuthorizationApiError
          ? err.message
          : err instanceof Error
            ? `invalid schema JSON: ${err.message}`
            : "change-alert request failed",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="tool-auth-panel">
      <h2>Trust diffs</h2>
      <form
        className="tool-auth-form"
        onSubmit={(event) => {
          event.preventDefault();
          void submitAlert();
        }}
      >
        <label>
          Tool registry entry id
          <input
            type="text"
            value={toolRegistryEntryId}
            onChange={(event) => setToolRegistryEntryId(event.target.value)}
          />
        </label>
        <label>
          MCP server id (optional)
          <input
            type="text"
            value={mcpServerId}
            onChange={(event) => setMcpServerId(event.target.value)}
          />
        </label>
        <label>
          Schema (JSON)
          <textarea value={schemaText} onChange={(event) => setSchemaText(event.target.value)} />
        </label>
        <label>
          Description
          <input
            type="text"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </label>
        <label>
          Changed by
          <input
            type="text"
            value={changedBy}
            onChange={(event) => setChangedBy(event.target.value)}
          />
        </label>
        <button type="submit" disabled={submitting || !canSubmit}>
          Submit observation
        </button>
      </form>

      {submitting && <p role="status">Submitting…</p>}
      {error && <p role="alert">{error}</p>}

      {alert && (
        <ul className="tool-auth-alert">
          <li>{`Fingerprint changed: ${alert.changed ? "yes" : "no"}`}</li>
          <li>{`Trust downgraded: ${alert.trust_downgraded ? "yes" : "no"}`}</li>
          {alert.previous_trust_state && alert.new_trust_state && (
            <li>{`Trust state: ${alert.previous_trust_state} → ${alert.new_trust_state}`}</li>
          )}
        </ul>
      )}
    </section>
  );
}

export function ToolAuthorizationInspector() {
  return (
    <div className="tool-auth">
      <EvaluatePanel />
      <RiskProfilePanel />
      <ChangeAlertPanel />
    </div>
  );
}
