import { useEffect, useState } from "react";

import { useAuth } from "../auth/AuthContext";
import {
  acknowledgeFinding,
  addInvestigationNote,
  createExportJob,
  fetchAssuranceRuns,
  fetchCoverage,
  fetchDashboardSummary,
  fetchExportJobs,
  fetchInvestigationNotes,
  fetchSessionTimeline,
  InvestigationApiError,
  markFindingFalsePositive,
  processExportJob,
  resolveFinding,
  runAssuranceSuite,
  syncIncidentForSession,
} from "./api";
import type {
  AssuranceRunRead,
  ControlCoverageScore,
  DashboardSummary,
  ExportFormat,
  ExportJobRead,
  FindingRead,
  IncidentRead,
  InvestigationNoteRead,
} from "./types";

/** AG-T079's executive/analyst dashboard: the aggregate counts
 * `investigation_service.get_dashboard_summary` computes from what this
 * module and the approval/MCP-trust modules have actually persisted - no
 * data manufactured for display, matching the backend's own documented
 * scope boundary. */
function DashboardPanel({ refreshToken }: { refreshToken: number }) {
  const { token } = useAuth();
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = async () => {
    if (!token) {
      return;
    }
    setLoading(true);
    setError(null);
    try {
      setSummary(await fetchDashboardSummary(token));
    } catch (err) {
      setError(err instanceof InvestigationApiError ? err.message : "failed to load dashboard");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!token) {
      return;
    }
    let cancelled = false;
    fetchDashboardSummary(token)
      .then((result) => {
        if (!cancelled) {
          setSummary(result);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof InvestigationApiError ? err.message : "failed to load dashboard");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [token, refreshToken]);

  return (
    <section className="investigation-panel">
      <h2>Dashboard</h2>
      <button type="button" onClick={() => void load()} disabled={loading}>
        {loading ? "Loading…" : "Refresh dashboard"}
      </button>
      {error && <p role="alert">{error}</p>}
      {summary && (
        <dl className="investigation-dashboard-stats">
          <dt>Total findings</dt>
          <dd>{summary.total_findings}</dd>
          <dt>Total incidents</dt>
          <dd>{summary.total_incidents}</dd>
          <dt>Pending approvals</dt>
          <dd>{summary.pending_approval_count}</dd>
          <dt>Overall control coverage</dt>
          <dd>{`${Math.round(summary.overall_coverage_score * 100)}%`}</dd>
        </dl>
      )}
    </section>
  );
}

/** AG-T075/T074's session timeline + incident correlation: shows every
 * finding recorded for a session in order, lets an analyst move a
 * finding through its lifecycle, and (re)syncs the one incident that
 * correlates the session's still-open findings
 * (`sync_incident_for_session`, AG-T074). */
function TimelinePanel({ onIncident }: { onIncident: (incident: IncidentRead | null) => void }) {
  const { token } = useAuth();
  const [sessionId, setSessionId] = useState(() => new URLSearchParams(window.location.search).get("session") ?? "");
  const [timeline, setTimeline] = useState<FindingRead[]>([]);
  const [incident, setIncident] = useState<IncidentRead | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  useEffect(() => {
    const linked = new URLSearchParams(window.location.search).get("session");
    if (!token || !linked) return;
    let active = true;
    fetchSessionTimeline(linked, token).then(rows => {
      if (active) setTimeline(rows);
    }).catch(() => { if (active) setError("Could not load the linked session."); });
    return () => { active = false; };
  }, [token]);

  const loadTimeline = async () => {
    if (!token || sessionId.trim().length === 0) {
      return;
    }
    setError(null);
    try {
      setTimeline(await fetchSessionTimeline(sessionId, token));
    } catch (err) {
      setError(err instanceof InvestigationApiError ? err.message : "failed to load timeline");
    }
  };

  const sync = async () => {
    if (!token || sessionId.trim().length === 0) {
      return;
    }
    setError(null);
    try {
      const result = await syncIncidentForSession(sessionId, token);
      setIncident(result);
      onIncident(result);
      setStatusMessage(`Incident ${result.id} is now ${result.status} (severity: ${result.severity}).`);
    } catch (err) {
      setError(err instanceof InvestigationApiError ? err.message : "failed to sync incident");
    }
  };

  const transition = async (findingId: string, action: "acknowledge" | "resolve" | "false-positive") => {
    if (!token) {
      return;
    }
    setError(null);
    try {
      const resolver =
        action === "acknowledge"
          ? acknowledgeFinding
          : action === "resolve"
            ? resolveFinding
            : markFindingFalsePositive;
      await resolver(findingId, token);
      await loadTimeline();
    } catch (err) {
      setError(err instanceof InvestigationApiError ? err.message : `${action} failed`);
    }
  };

  return (
    <section className="investigation-panel">
      <h2>Session timeline</h2>
      <label>
        Session id
        <input type="text" value={sessionId} onChange={(event) => setSessionId(event.target.value)} />
      </label>
      <div className="investigation-actions">
        <button type="button" disabled={sessionId.trim().length === 0} onClick={() => void loadTimeline()}>
          Load timeline
        </button>
        <button type="button" disabled={sessionId.trim().length === 0} onClick={() => void sync()}>
          Sync incident
        </button>
      </div>

      {error && <p role="alert">{error}</p>}
      {statusMessage && <p role="status">{statusMessage}</p>}
      {incident && (
        <p>{`Incident: ${incident.id} — status ${incident.status}, severity ${incident.severity}, findings: ${incident.finding_ids.length}`}</p>
      )}

      {timeline.length === 0 ? (
        <p>No findings loaded for this session yet.</p>
      ) : (
        <ul className="investigation-finding-list">
          {timeline.map((finding) => (
            <li key={finding.id}>
              <span>{`[${finding.severity}] ${finding.title} — ${finding.status} (seen ${finding.occurrence_count}x)`}</span>
              <div className="investigation-actions">
                <button
                  type="button"
                  disabled={finding.status !== "open"}
                  onClick={() => void transition(finding.id, "acknowledge")}
                >
                  Acknowledge
                </button>
                <button
                  type="button"
                  disabled={finding.status === "resolved" || finding.status === "false_positive"}
                  onClick={() => void transition(finding.id, "resolve")}
                >
                  Resolve
                </button>
                <button
                  type="button"
                  disabled={finding.status === "resolved" || finding.status === "false_positive"}
                  onClick={() => void transition(finding.id, "false-positive")}
                >
                  False positive
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** AG-T076's investigation workspace notes: free-text analyst notes
 * against the incident currently selected in `TimelinePanel`. */
function NotesPanel({ incident }: { incident: IncidentRead | null }) {
  const { token } = useAuth();
  const [notes, setNotes] = useState<InvestigationNoteRead[]>([]);
  const [author, setAuthor] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token || !incident) {
      return;
    }
    let cancelled = false;
    fetchInvestigationNotes(incident.id, token)
      .then((result) => {
        if (!cancelled) {
          setNotes(result);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof InvestigationApiError ? err.message : "failed to load notes");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [token, incident]);

  const submit = async () => {
    if (!token || !incident || author.trim().length === 0 || note.trim().length === 0) {
      return;
    }
    setError(null);
    try {
      const created = await addInvestigationNote(incident.id, { author, note }, token);
      setNotes((current) => [...current, created]);
      setNote("");
    } catch (err) {
      setError(err instanceof InvestigationApiError ? err.message : "failed to add note");
    }
  };

  return (
    <section className="investigation-panel">
      <h2>Investigation notes</h2>
      {!incident && <p>Sync an incident above to add or view notes.</p>}
      {incident && (
        <>
          {error && <p role="alert">{error}</p>}
          <ul className="investigation-note-list">
            {notes.map((entry) => (
              <li key={entry.id}>{`${entry.author}: ${entry.note}`}</li>
            ))}
          </ul>
          <label>
            Author
            <input type="text" value={author} onChange={(event) => setAuthor(event.target.value)} />
          </label>
          <label>
            Note
            <textarea value={note} onChange={(event) => setNote(event.target.value)} />
          </label>
          <button
            type="button"
            disabled={author.trim().length === 0 || note.trim().length === 0}
            onClick={() => void submit()}
          >
            Add note
          </button>
        </>
      )}
    </section>
  );
}

/** AG-T077/T078's safe assurance suite + control coverage: runs the
 * on-disk fixture corpora against the real detection logic
 * (`run_assurance_suite`) and shows the resulting per-category coverage
 * score (`compute_current_coverage`). */
function AssurancePanel({ onRan }: { onRan: () => void }) {
  const { token } = useAuth();
  const [runs, setRuns] = useState<AssuranceRunRead[]>([]);
  const [coverage, setCoverage] = useState<ControlCoverageScore | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadCoverage = async () => {
    if (!token) {
      return;
    }
    try {
      setCoverage(await fetchCoverage(token));
      setRuns(await fetchAssuranceRuns(token));
    } catch (err) {
      setError(err instanceof InvestigationApiError ? err.message : "failed to load coverage");
    }
  };

  // Loads on mount and whenever the token changes - state is only set from
  // inside the .then()/.catch() callbacks (never synchronously in the effect
  // body), the same pattern ApprovalQueue's QueuePanel fetch effect uses.
  useEffect(() => {
    if (!token) {
      return;
    }
    let cancelled = false;
    Promise.all([fetchCoverage(token), fetchAssuranceRuns(token)])
      .then(([coverageResult, runsResult]) => {
        if (!cancelled) {
          setCoverage(coverageResult);
          setRuns(runsResult);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof InvestigationApiError ? err.message : "failed to load coverage");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  const run = async () => {
    if (!token) {
      return;
    }
    setRunning(true);
    setError(null);
    try {
      await runAssuranceSuite(token);
      await loadCoverage();
      onRan();
    } catch (err) {
      setError(err instanceof InvestigationApiError ? err.message : "assurance run failed");
    } finally {
      setRunning(false);
    }
  };

  const latestRun = runs[0] ?? null;

  return (
    <section className="investigation-panel">
      <h2>Safe assurance suite</h2>
      <button type="button" onClick={() => void run()} disabled={running}>
        {running ? "Running…" : "Run assurance suite"}
      </button>
      {error && <p role="alert">{error}</p>}
      {latestRun && (
        <p>{`Last run: ${latestRun.passed_cases}/${latestRun.total_cases} cases passed.`}</p>
      )}
      {coverage && (
        <table className="investigation-coverage-table">
          <thead>
            <tr>
              <th>Category</th>
              <th>Configured</th>
              <th>Score</th>
              <th>Reasons</th>
            </tr>
          </thead>
          <tbody>
            {coverage.categories.map((entry) => (
              <tr key={entry.category}>
                <td>{entry.category}</td>
                <td>{entry.configured ? "yes" : "no"}</td>
                <td>{`${Math.round(entry.score * 100)}%`}</td>
                <td>{entry.reason_codes.join(", ") || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

/** AG-T080's async-shaped report exports: create a `PENDING` export job
 * and process it (`ExportStatus`'s state machine), so the UI's contract
 * matches what a future real background worker would present unchanged. */
function ExportsPanel() {
  const { token } = useAuth();
  const [exportType, setExportType] = useState("findings");
  const [format, setFormat] = useState<ExportFormat>("json");
  const [requestedBy, setRequestedBy] = useState("");
  const [jobs, setJobs] = useState<ExportJobRead[]>([]);
  const [error, setError] = useState<string | null>(null);

  const loadJobs = async () => {
    if (!token) {
      return;
    }
    try {
      setJobs(await fetchExportJobs(token));
    } catch (err) {
      setError(err instanceof InvestigationApiError ? err.message : "failed to load export jobs");
    }
  };

  useEffect(() => {
    if (!token) {
      return;
    }
    let cancelled = false;
    fetchExportJobs(token)
      .then((result) => {
        if (!cancelled) {
          setJobs(result);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof InvestigationApiError ? err.message : "failed to load export jobs");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  const createAndProcess = async () => {
    if (!token || requestedBy.trim().length === 0) {
      return;
    }
    setError(null);
    try {
      const created = await createExportJob(
        { export_type: exportType, format, requested_by: requestedBy },
        token,
      );
      await processExportJob(created.id, token);
      await loadJobs();
    } catch (err) {
      setError(err instanceof InvestigationApiError ? err.message : "export job failed");
    }
  };

  return (
    <section className="investigation-panel">
      <h2>Reports &amp; exports</h2>
      <label>
        Export type
        <select value={exportType} onChange={(event) => setExportType(event.target.value)}>
          <option value="findings">findings</option>
          <option value="incidents">incidents</option>
        </select>
      </label>
      <label>
        Format
        <select value={format} onChange={(event) => setFormat(event.target.value as ExportFormat)}>
          <option value="json">json</option>
          <option value="csv">csv</option>
          <option value="pdf">pdf</option>
        </select>
      </label>
      <label>
        Requested by
        <input
          type="text"
          value={requestedBy}
          onChange={(event) => setRequestedBy(event.target.value)}
        />
      </label>
      <button
        type="button"
        disabled={requestedBy.trim().length === 0}
        onClick={() => void createAndProcess()}
      >
        Create and run export
      </button>
      {error && <p role="alert">{error}</p>}
      <ul className="investigation-export-list">
        {jobs.map((job) => (
          <li key={job.id}>{`${job.export_type} (${job.format}) — ${job.status}`}</li>
        ))}
      </ul>
    </section>
  );
}

export function InvestigationWorkspace() {
  const [dashboardRefreshToken, setDashboardRefreshToken] = useState(0);
  const [selectedIncident, setSelectedIncident] = useState<IncidentRead | null>(null);

  return (
    <div className="investigation">
      <DashboardPanel refreshToken={dashboardRefreshToken} />
      <TimelinePanel onIncident={setSelectedIncident} />
      <NotesPanel incident={selectedIncident} />
      <AssurancePanel onRan={() => setDashboardRefreshToken((value) => value + 1)} />
      <ExportsPanel />
    </div>
  );
}
