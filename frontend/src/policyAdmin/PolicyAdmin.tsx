import { OrganizationLookup } from "./OrganizationLookup";
import { useEffect, useState } from "react";

import { useAuth } from "../auth/AuthContext";
import {
  activatePolicyVersion,
  evaluateActivePolicy,
  fetchPolicyVersions,
  importPolicyVersion,
  previewPolicyVersionChange,
  runPolicyVersionTests,
  PolicyAdminApiError,
} from "./api";
import type { PolicyChangePreview, PolicyTestRunSummary, PolicyVersionRead } from "./types";

const DEFAULT_POLICY_ID = "demo-policy";

function parseJsonObject(text: string): Record<string, unknown> {
  const parsed = JSON.parse(text) as unknown;
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error("must be a JSON object");
  }
  return parsed as Record<string, unknown>;
}

function parseFacts(text: string): Record<string, string> {
  const parsed = parseJsonObject(text.trim().length === 0 ? "{}" : text);
  const facts: Record<string, string> = {};
  for (const [key, value] of Object.entries(parsed)) {
    facts[key] = String(value);
  }
  return facts;
}

/** AG-T081's "versioned policy editor/import" half: imports raw JSON
 * content (validated server-side by `rule_dsl.parse_policy_content`) as a
 * new draft version of `policyId` - never activates it itself, that is a
 * deliberate separate step (`VersionsPanel`'s activate button) so a draft
 * can always be previewed/tested first. */
function ImportPanel({
  policyId,
  onImported,
}: {
  policyId: string;
  onImported: () => void;
}) {
  const { token } = useAuth();
  const [contentText, setContentText] = useState(
    `{\n  "policy_id": "${DEFAULT_POLICY_ID}",\n  "version": 1,\n  "rules": []\n}`,
  );
  const [changeSummary, setChangeSummary] = useState("");
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [imported, setImported] = useState<PolicyVersionRead | null>(null);

  const submit = async () => {
    if (!token) {
      return;
    }
    setImporting(true);
    setError(null);
    try {
      const content = parseJsonObject(contentText);
      const result = await importPolicyVersion(
        {
          policy_id: policyId,
          content,
          ...(changeSummary.trim().length > 0 ? { change_summary: changeSummary } : {}),
        },
        token,
      );
      setImported(result);
      onImported();
    } catch (err) {
      setImported(null);
      setError(
        err instanceof PolicyAdminApiError
          ? err.message
          : err instanceof Error
            ? `invalid content JSON: ${err.message}`
            : "import failed",
      );
    } finally {
      setImporting(false);
    }
  };

  return (
    <section className="policy-admin-panel">
      <h2>Import a policy version</h2>
      <form
        className="policy-admin-form"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <label>
          Content (JSON)
          <textarea
            aria-label="Policy content"
            value={contentText}
            onChange={(event) => setContentText(event.target.value)}
            rows={10}
          />
        </label>
        <label>
          Change summary
          <input
            type="text"
            value={changeSummary}
            onChange={(event) => setChangeSummary(event.target.value)}
          />
        </label>
        <button type="submit" disabled={importing}>
          Import as new draft
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {imported && (
        <p role="status">
          {`Imported ${imported.policy_id} version ${imported.version} (status: ${imported.status}).`}
        </p>
      )}
    </section>
  );
}

/** AG-T081's "change preview, tests and activation workflow" half: lists
 * every version of `policyId`, and for the selected one lets an admin
 * preview its rule-level diff against the active version, dry-run test it
 * against the fixture corpus, and publish/roll back to it - all through
 * the same `activate` endpoint (publish and rollback are the same
 * operation, just pointed at a different version number). */
function VersionsPanel({ policyId, refreshToken }: { policyId: string; refreshToken: number }) {
  const { token } = useAuth();
  const [versions, setVersions] = useState<PolicyVersionRead[]>([]);
  const [selectedVersion, setSelectedVersion] = useState<number | null>(null);
  const [preview, setPreview] = useState<PolicyChangePreview | null>(null);
  const [testSummary, setTestSummary] = useState<PolicyTestRunSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const loadVersions = async () => {
    if (!token) {
      return;
    }
    try {
      const result = await fetchPolicyVersions(policyId, token);
      setVersions(result);
      setError(null);
    } catch (err) {
      setError(err instanceof PolicyAdminApiError ? err.message : "failed to load versions");
    }
  };

  useEffect(() => {
    if (!token) {
      return;
    }
    let cancelled = false;
    fetchPolicyVersions(policyId, token)
      .then((result) => {
        if (!cancelled) {
          setVersions(result);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof PolicyAdminApiError ? err.message : "failed to load versions");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [token, policyId, refreshToken]);

  const selected = versions.find((row) => row.version === selectedVersion) ?? null;

  const loadPreview = async () => {
    if (!token || !selected) {
      return;
    }
    setError(null);
    try {
      setPreview(await previewPolicyVersionChange(selected.id, token));
    } catch (err) {
      setError(err instanceof PolicyAdminApiError ? err.message : "preview failed");
    }
  };

  const runTests = async () => {
    if (!token || !selected) {
      return;
    }
    setError(null);
    try {
      setTestSummary(await runPolicyVersionTests(selected.id, token));
    } catch (err) {
      setError(err instanceof PolicyAdminApiError ? err.message : "dry-run test failed");
    }
  };

  const activate = async () => {
    if (!token || !selected) {
      return;
    }
    setError(null);
    try {
      const result = await activatePolicyVersion(policyId, { version: selected.version }, token);
      setStatusMessage(`${result.policy_id} version ${result.version} is now active.`);
      await loadVersions();
    } catch (err) {
      setError(err instanceof PolicyAdminApiError ? err.message : "activate failed");
    }
  };

  return (
    <section className="policy-admin-panel">
      <h2>Versions</h2>
      {error && <p role="alert">{error}</p>}
      {statusMessage && <p role="status">{statusMessage}</p>}

      {versions.length === 0 ? (
        <p>No versions imported yet for this policy.</p>
      ) : (
        <ul className="policy-admin-version-list">
          {versions.map((row) => (
            <li key={row.id}>
              <button
                type="button"
                className={row.version === selectedVersion ? "policy-version-row active" : "policy-version-row"}
                onClick={() => {
                  setSelectedVersion(row.version);
                  setPreview(null);
                  setTestSummary(null);
                }}
              >
                {`v${row.version} — ${row.status} (${row.source})`}
              </button>
            </li>
          ))}
        </ul>
      )}

      {selected && (
        <div className="policy-admin-version-detail">
          <h3>{`Version ${selected.version}`}</h3>
          <p>{selected.change_summary ?? "No change summary."}</p>
          <div className="policy-admin-actions">
            <button type="button" onClick={() => void loadPreview()}>
              Preview change
            </button>
            <button type="button" onClick={() => void runTests()}>
              Run dry-run tests
            </button>
            <button
              type="button"
              disabled={selected.status === "active"}
              onClick={() => void activate()}
            >
              {selected.status === "archived" ? "Roll back to this version" : "Publish this version"}
            </button>
          </div>

          {preview && (
            <ul aria-label="Change preview">
              <li>{`Added rules: ${preview.added_rules.join(", ") || "none"}`}</li>
              <li>{`Removed rules: ${preview.removed_rules.join(", ") || "none"}`}</li>
              <li>{`Changed rules: ${preview.changed_rules.join(", ") || "none"}`}</li>
              <li>{`Default decision changed: ${preview.default_decision_changed ? "yes" : "no"}`}</li>
            </ul>
          )}

          {testSummary && (
            <p role="status">
              {`Dry-run: ${testSummary.passed_cases}/${testSummary.total_cases} cases passed.`}
            </p>
          )}
        </div>
      )}
    </section>
  );
}

/** Evaluates `policyId`'s currently active version against a caller-typed
 * fact set - the same decision function a real enforcement point would
 * call, exposed here so an admin can see exactly what a published (or
 * rolled-back) version now decides before anything downstream does. */
function EvaluatePanel({ policyId }: { policyId: string }) {
  const { token } = useAuth();
  const [factsText, setFactsText] = useState('{\n  "side_effect_class": "high_risk"\n}');
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);

  const evaluate = async () => {
    if (!token) {
      return;
    }
    setError(null);
    setResult(null);
    try {
      const facts = parseFacts(factsText);
      const outcome = await evaluateActivePolicy(policyId, { facts }, token);
      setResult(
        `Decision: ${outcome.decision}${outcome.matched_rule ? ` (matched rule: ${outcome.matched_rule})` : " (default decision, no rule matched)"}`,
      );
    } catch (err) {
      setResult(null);
      setError(
        err instanceof PolicyAdminApiError
          ? err.message
          : err instanceof Error
            ? `invalid facts JSON: ${err.message}`
            : "evaluate failed",
      );
    }
  };

  return (
    <section className="policy-admin-panel">
      <h2>Evaluate active policy</h2>
      <label>
        Facts (JSON)
        <textarea
          aria-label="Facts"
          value={factsText}
          onChange={(event) => setFactsText(event.target.value)}
          rows={4}
        />
      </label>
      <button type="button" onClick={() => void evaluate()}>
        Evaluate
      </button>
      {error && <p role="alert">{error}</p>}
      {result && <p role="status">{result}</p>}
    </section>
  );
}

export function PolicyAdmin() {
  const [policyId, setPolicyId] = useState(DEFAULT_POLICY_ID);
  const [refreshToken, setRefreshToken] = useState(0);

  return (
    <div className="policy-admin">
      <label>
        Policy id
        <input type="text" value={policyId} onChange={(event) => setPolicyId(event.target.value)} />
      </label>
      <ImportPanel policyId={policyId} onImported={() => setRefreshToken((value) => value + 1)} />
      <VersionsPanel policyId={policyId} refreshToken={refreshToken} />
      <EvaluatePanel policyId={policyId} />
      <OrganizationLookup />
    </div>
  );
}
