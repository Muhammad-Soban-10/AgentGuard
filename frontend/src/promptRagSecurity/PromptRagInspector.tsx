import { useState } from "react";

import { useAuth } from "../auth/AuthContext";
import { inspectPromptAndRagContext, PromptRagApiError } from "./api";
import { TRUST_STATES } from "./types";
import type { PromptRagInspectionResponse, RetrievedChunkInput, TrustState } from "./types";

interface ChunkFormState {
  content: string;
  allowedAgentsText: string;
  sourceTrustState: TrustState;
  hasSignature: boolean;
}

function emptyChunk(): ChunkFormState {
  return { content: "", allowedAgentsText: "", sourceTrustState: "untrusted", hasSignature: false };
}

function parseAllowedAgents(text: string): string[] {
  return text
    .split(",")
    .map((agent) => agent.trim())
    .filter((agent) => agent.length > 0);
}

function toChunkInput(chunk: ChunkFormState): RetrievedChunkInput {
  return {
    content: chunk.content,
    allowed_agents: parseAllowedAgents(chunk.allowedAgentsText),
    source_trust_state: chunk.sourceTrustState,
    has_signature: chunk.hasSignature,
  };
}

export function PromptRagInspector() {
  const { token } = useAuth();
  const [systemInstructions, setSystemInstructions] = useState("");
  const [userMessage, setUserMessage] = useState("");
  const [requestingAgentId, setRequestingAgentId] = useState("");
  const [chunks, setChunks] = useState<ChunkFormState[]>([]);
  const [report, setReport] = useState<PromptRagInspectionResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const addChunk = () => setChunks((prev) => [...prev, emptyChunk()]);
  const removeChunk = (index: number) =>
    setChunks((prev) => prev.filter((_, i) => i !== index));
  const updateChunk = (index: number, patch: Partial<ChunkFormState>) =>
    setChunks((prev) => prev.map((chunk, i) => (i === index ? { ...chunk, ...patch } : chunk)));

  const runInspection = async () => {
    if (!token || userMessage.trim().length === 0) {
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const result = await inspectPromptAndRagContext(
        {
          system_instructions: systemInstructions.trim() || undefined,
          user_message: userMessage,
          attachments: [],
          retrieved_chunks: chunks.map(toChunkInput),
          requesting_agent_id: requestingAgentId.trim() || undefined,
        },
        token,
      );
      setReport(result);
    } catch (err) {
      setReport(null);
      setError(err instanceof PromptRagApiError ? err.message : "inspection request failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="prompt-rag">
      <form
        className="prompt-rag-form"
        onSubmit={(event) => {
          event.preventDefault();
          void runInspection();
        }}
      >
        <label>
          System instructions
          <textarea
            value={systemInstructions}
            onChange={(event) => setSystemInstructions(event.target.value)}
          />
        </label>

        <label>
          User message
          <textarea
            required
            value={userMessage}
            onChange={(event) => setUserMessage(event.target.value)}
          />
        </label>

        <label>
          Requesting agent id
          <input
            type="text"
            value={requestingAgentId}
            onChange={(event) => setRequestingAgentId(event.target.value)}
          />
        </label>

        <fieldset className="prompt-rag-chunks">
          <legend>Retrieved chunks</legend>
          {chunks.map((chunk, index) => (
            <div className="prompt-rag-chunk" key={index}>
              <label>
                {`Chunk ${index + 1} content`}
                <textarea
                  value={chunk.content}
                  onChange={(event) => updateChunk(index, { content: event.target.value })}
                />
              </label>
              <label>
                {`Chunk ${index + 1} allowed agents`}
                <input
                  type="text"
                  value={chunk.allowedAgentsText}
                  onChange={(event) =>
                    updateChunk(index, { allowedAgentsText: event.target.value })
                  }
                />
              </label>
              <label>
                {`Chunk ${index + 1} source trust state`}
                <select
                  value={chunk.sourceTrustState}
                  onChange={(event) =>
                    updateChunk(index, { sourceTrustState: event.target.value as TrustState })
                  }
                >
                  {TRUST_STATES.map((state) => (
                    <option key={state} value={state}>
                      {state}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {`Chunk ${index + 1} signed`}
                <input
                  type="checkbox"
                  checked={chunk.hasSignature}
                  onChange={(event) =>
                    updateChunk(index, { hasSignature: event.target.checked })
                  }
                />
              </label>
              <button type="button" onClick={() => removeChunk(index)}>
                {`Remove chunk ${index + 1}`}
              </button>
            </div>
          ))}
          <button type="button" onClick={addChunk}>
            Add retrieved chunk
          </button>
        </fieldset>

        <button type="submit" disabled={submitting || userMessage.trim().length === 0}>
          Run inspection
        </button>
      </form>

      {submitting && <p role="status">Running inspection…</p>}
      {error && <p role="alert">{error}</p>}

      {report && (
        <div className="prompt-rag-report">
          <section>
            <h2>Segments &amp; policy actions</h2>
            <table>
              <thead>
                <tr>
                  <th>Zone</th>
                  <th>Label</th>
                  <th>Action</th>
                  <th>Included</th>
                </tr>
              </thead>
              <tbody>
                {report.segments.map((segment) => (
                  <tr key={segment.label} className={`action-${segment.action}`}>
                    <td>{segment.zone}</td>
                    <td>{segment.label}</td>
                    <td>{segment.action}</td>
                    <td>{segment.included ? "yes" : "no"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section>
            <h2>Injection findings</h2>
            {report.findings.length === 0 ? (
              <p>No injection findings.</p>
            ) : (
              <ul>
                {report.findings.map((finding, index) => (
                  <li key={index}>
                    {`${finding.rule_id} (${finding.severity}) in ${finding.label}: `}
                    <em>{finding.matched_snippet}</em>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section>
            <h2>Retrieval decisions</h2>
            {report.retrieval_decisions.length === 0 ? (
              <p>No retrieval decisions (no requesting agent id was given).</p>
            ) : (
              <ul>
                {report.retrieval_decisions.map((decision) => (
                  <li key={decision.chunk_id}>
                    {`${decision.chunk_id}: ${decision.authorized ? "authorized" : "denied"} (${decision.reason_code})`}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section>
            <h2>Trust scores</h2>
            <ul>
              {Object.entries(report.trust_scores).map(([label, score]) => (
                <li key={label} className={`risk-${score.risk_level}`}>
                  {`${label}: ${score.risk_level} (${score.points} pts) — ${score.reason_codes.join(", ")}`}
                </li>
              ))}
            </ul>
          </section>

          <section>
            <h2>Assembled safe context</h2>
            <pre>{report.assembled_safe_context}</pre>
          </section>
        </div>
      )}
    </div>
  );
}
