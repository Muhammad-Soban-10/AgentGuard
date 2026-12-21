# AG-T089 — Privacy and secret audit

Scope per the task register: "Scan code/logs/evidence for raw secrets and excessive prompt/context
retention." Read-only audit; findings below note which are pre-existing-and-fine, which are
genuine gaps, and which (if any) required a code change.

## Method

1. A `detect-secrets` v1.5.0 baseline scan (`detect-secrets scan --all-files`) across the entire
   repository tree, excluding VCS/build/cache directories.
2. A manual review of every `logger.*(..., extra={...})` call site in `backend/app`, `gateway/app`
   and `workers/` that could carry caller-supplied content, checking whether it goes through a
   redaction pass first.
3. A manual review of every place durable evidence/export/report content is assembled or persisted
   (investigation exports, prompt-defense transforms, DLP scan, approval sandbox previews, gateway
   event records), checking against ADR-0004's "raw content is never inlined into a database row"
   rule and against whether caller-supplied content reaches storage unredacted.
4. A repository-wide search for where the two retention settings
   (`evidence_retention_days`, `export_retention_hours`) are actually consumed, to check whether the
   configured retention policy is enforced anywhere.

## 1. Secret scan results: 27 files flagged, 0 genuine secrets

The full flagged-line list is reproduced below. Every finding falls into one of four categories,
none of which is a real leaked credential:

| Category | Files | Why it's not a finding |
|---|---|---|
| Development placeholder credentials | `.env.example:6`, `backend/app/core/config.py:31`, `docker-compose.yml:7,30,50`, `deployments/keycloak/README.md:5` | These are the documented `change-me` / `agentguard:agentguard` template values. `Settings._reject_placeholder_secrets_outside_development` (`backend/app/core/config.py`) actively refuses to start the process if any of them are still set with `app_env` in `staging`/`production` — they cannot reach a real deployment silently. |
| Test fixtures exercising secret-handling code | `backend/tests/conftest.py:150`, `test_config.py:17,21,41,42,63,108`, `test_sdk_signing.py:16`, `gateway/app/core/config.py:25`, `gateway/app/security/client_auth.py:25`, `gateway/tests/test_client_auth.py:180`, `test_gateway_log_redaction.py:26`, `test_redaction.py:12,17,85,116`, `tests/integration/test_keycloak_oidc.py:52`, `tests/integration/test_postgres_integration.py:15` | Fake values used specifically to test that config validation, HMAC signing, and log redaction behave correctly. `gateway/tests/test_redaction.py` in particular exists to prove a fake AWS key *does* get redacted before logging. |
| Alembic revision-id false positives | All 11 files under `database/migrations/versions/` | `detect-secrets`'s "Hex High Entropy String" heuristic matches Alembic's `revision = "..."` / `down_revision = "..."` hex identifiers — these are migration IDs, not secrets. |
| Intentional synthetic DLP test corpus | `fixtures/output_dlp/leakage_corpus.json:25,37` | This file's entire purpose (AG-T067) is to give the DLP scanner realistic-looking secret patterns to detect. `fixtures/README.md` already states "All supplied fixture content is synthetic." |

Raw scan output (line-level): `.env.example:6`, `backend/app/core/config.py:31`,
`backend/tests/conftest.py:150`, `backend/tests/test_config.py:17,21,41,42,63,108`,
`backend/tests/test_identifiers.py:122` (a UUID matched as a hex string — also a false positive),
`backend/tests/test_sdk_signing.py:16`, all 11 migration files (one line each, two files with two),
`deployments/keycloak/README.md:5`, `docker-compose.yml:7,30,50`,
`fixtures/output_dlp/leakage_corpus.json:25,37`, `gateway/app/core/config.py:25`,
`gateway/app/security/client_auth.py:25`, `gateway/tests/test_client_auth.py:180`,
`gateway/tests/test_gateway_log_redaction.py:26`, `gateway/tests/test_redaction.py:12,17,85,116`,
`tests/integration/test_keycloak_oidc.py:52`, `tests/integration/test_postgres_integration.py:15`.

## 2. Log redaction coverage: clean

Every log call site in `api`/`gateway`/`worker` that could carry caller-influenced content was
traced individually:

- `gateway/app/main.py:132` — the one place a full caller-supplied envelope payload is logged —
  passes it through `redact_mapping(envelope.payload)` first (AG-T029), before the log line is ever
  emitted.
- `gateway/app/main.py:172` (the stream-outcome log) only carries `stream_status`,
  `stream_decision`, `correlation_id` — never response content.
- `workers/worker.py:70,124` only carry `job_id`/`job_type`/`event_type` — never job payload
  content.
- `gateway/app/domain/agent_spans.py:84` logs only the *names* of any hidden-chain-of-thought-shaped
  fields it strips from an incoming agent event, never their values — this is a direct, positive
  enforcement of the project's own stated rule ("Do not collect hidden chain-of-thought," `README.md`).

No call site was found anywhere in `backend/app`, `gateway/app`, or `workers/` that logs raw
prompt text, tool arguments/results, or retrieved RAG content without a redaction pass first.

## 3. Evidence, export and internal-record content

- `backend/app/domain/investigation/exports.py` runs every free-text field (investigator notes,
  finding summaries) through the DLP scanner (`redact_leaks`) before it is assembled into a
  CSV/JSON/PDF export — so content leaving the system as a downloadable report is scrubbed.
- `backend/app/domain/prompt_defense/transform.py` and `backend/app/domain/approval/sandbox.py`
  both reuse the same `redact_leaks` pass before assembling the "safe" prompt context / a sandbox
  preview shown back to a caller.
- The prompt/RAG inspection endpoint (`services/prompt_rag_inspection_service.py`) is fully
  stateless — it never writes a request's prompt or retrieved-chunk content to any repository. A
  prompt submitted through it today is retained nowhere beyond the single request/response cycle.
- `backend/app/domain/memory_security/models.py`'s `AgentMessageEvent.content_digest` stores only a
  SHA-256 digest of an inter-agent message, never the message body — by its own docstring, "digest,
  not the payload," matching ADR-0004's rule for evidence content generally.

Two places genuinely do retain full-fidelity, unredacted content internally, and are worth stating
plainly rather than treating as an oversight:

- `backend/app/domain/gateway_events/models.py`'s `GatewayEventRecord.payload` (a JSON column) and
  `backend/app/domain/investigation/models.py`'s `InvestigationNote.note` (free text) both persist
  full caller/investigator content with no redaction pass on write. Tracing the actual system design
  (rather than assuming this is a bug) shows a consistent boundary: content that **leaves** the
  system — a log line, an export file — is redacted; the internal authoritative record an
  investigator needs to actually work an incident from is kept at full fidelity, exactly as a real
  DLP/incident-response tool has to (redacting a secret out of the one record that proves a secret
  leaked would defeat the record's purpose). This is a legitimate design boundary, not a leak — but
  it does mean these two columns are the ones `evidence_retention_days` is actually meant to bound
  (see finding below), and that read access to them should stay behind the existing `READ` RBAC
  permission (it already does — both are only reachable through `require_permission`-guarded
  endpoints).
- `backend/app/domain/rag_ingestion/models.py`'s `RetrievedChunkProvenance.content` (`String(32_000)`)
  stores the actual ingested RAG chunk text, size-capped at 32,000 characters. This is the module's
  designed job — RAG *context-integrity/provenance* tracking is meaningless without keeping what was
  actually ingested — not incidental over-retention, but it is real retained content and, like the
  two columns above, falls under the retention gap below rather than any redaction gap.

## 4. Findings

**Finding A (informational, no action needed).** No hardcoded production secret exists anywhere in
the repository. The one path that logs full caller-supplied content redacts it first; every other
log call site never carries content that needed redacting in the first place.

**Finding B (gap — configured, not enforced).** `evidence_retention_days` (default 90) and
`export_retention_hours` (default 24) are defined and validated in `Settings`
(`backend/app/core/config.py`) but are **not referenced anywhere else in the codebase** — no
deletion job, no TTL, no scheduled sweep exists. This traces back to the same root cause already
identified while surveying the project's overall status: `workers/worker.py` is a heartbeat/tracing
skeleton today, not a real Arq job runner (`ADR-0005`'s job framework is a declared dependency, not
yet wired up), so there is currently no process that *could* run a retention sweep even if one were
written. Net effect: `GatewayEventRecord.payload`, `InvestigationNote.note`, and
`RetrievedChunkProvenance.content` — the three places identified above that hold full-fidelity
retained content — have no expiry today. This is the one concrete "excessive retention" finding
this audit turned up, and it is a real gap worth tracking as its own follow-up task once background
jobs exist, not something fixable within this audit's own scope.

**Finding C (design note, not a gap).** ADR-0004 states evidence/report/export content should live
in object storage, referenced from Postgres by path + SHA-256 hash, "never inlined into a database
row." `investigation/models.py`'s `ExportJob.content` (a `Text` column) currently holds a completed
export's full content directly in Postgres rather than in MinIO. This is consistent with — not
separate from — the already-documented fact that `core/object_storage.py` is fully built and unit
tested but not yet called by any real feature (see the architecture field guide, Q14/Q15): the
object-storage leg of the export pipeline specifically hasn't been wired up yet. Content here is
already DLP-redacted before assembly (§3), so this is an ADR-0004 storage-location deviation to
close later, not a privacy leak today.

## Verdict

No raw secret exists in code, logs, or evidence content. Logging redaction is complete and
consistent everywhere caller-supplied content could reach a log line. Retention is *configured* but
not yet *enforced* pending real background-job infrastructure (Finding B) — recorded here as the
audit's one actionable gap for a future task, rather than papered over.
