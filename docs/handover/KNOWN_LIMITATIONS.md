> Historical engineering notes. See the [current project report](../../output/pdf/AgentGuard-product-report.pdf) for the local AI build, tested scope and outstanding work.

# AgentGuard — Known Limitations

The single consolidated list of every real gap this project has. Nothing here is
hypothetical: each item is either a documented environment constraint that forced
a stated substitution, or a genuinely un-implemented piece of the design.

This document is the honest counterpart to `ACCEPTANCE_CHECKLIST.md` and should be
read alongside it, not instead of it.

---

## Current delivery and outstanding decisions

| Area | Implemented and locally verifiable | Remaining production work |
| --- | --- | --- |
| Governance | The manifest, task tracker and audit trail are available. | AG-T001 architecture approval, independent security review and release acceptance require human reviewers. Earlier commit history cannot be reconstructed. |
| Execution and approval | The deterministic local support agent calls AgentGuard's tool policy engine, creates a real approval and credits a fictional order in PostgreSQL. The authenticated approver is recorded by the API. A row lock and one transaction bind the credit and investigation event to one order. | Real refund providers need a scoped connector, credentials, provider-side idempotency and reconciliation. The local ledger does not mint a general-purpose execution token for an approved external action. That protocol still needs an ADR decision. |
| Retention | The evidence store enforces the evidence age limit on reads, listing and existence checks. Expired export responses omit content while preserving audit metadata. | Physical purging, legal holds, backup retention and access outside these application interfaces require an operator-approved storage policy. |
| Workers | Arq schedules the worker heartbeat and accepts JSON-encoded trace and gateway-event jobs with configured concurrency. | Some services still generate exports and sync connectors inline. Moving them requires durable producer integration and monitoring. |
| Backups | The documented database and object restoration procedures were exercised against fresh destinations. The Windows backup runner supports daily scheduling. | The operator must choose a backup destination and enable the schedule. Off-machine redundancy, production recovery targets and restore drills are deployment decisions. |
| Deployment | The Compose images build locally and include the previously missing tracing dependency. | Registry publication, actual Kubernetes rollout, production TLS, secret management and authentication configuration require deployment infrastructure. |
| Detection | Versioned deterministic policies and synthetic assurance cases cover all six tracked categories, including stable and changed MCP capabilities. | Coverage measures fixture outcomes. A trained classifier requires an evaluated model, data and acceptance criteria. |
| Organization administration | The dedicated elevated role can look up directory metadata for a known organization ID with an audited reason. Tenant-scoped business endpoints retain their existing access rules. | Additional cross-tenant operations require narrowly defined privileges and business requirements. |

## Closed since the previous release

Recorded here rather than deleted, so a reviewer comparing releases can see what
changed and verify it rather than taking the claim on trust.

| Previously | Now |
|---|---|
| No HTTP surface for agent sessions or delegations | `/api/v1/agent-sessions`, `/api/v1/delegations`, `/agent-sessions/{id}/effective-scope` — `backend/tests/test_new_api_surfaces.py` |
| No HTTP surface for memory security | `/api/v1/memory-security/*` (compartments, guarded read/write, provenance, agent messages) |
| No queryable record of a denied memory access | Every denial writes an `AuditResult.DENIED` audit record in its own committed transaction, then returns 403 |
| No execution-trace or gateway-decision surface | `/api/v1/traces/events`, with payloads behind `AUDIT_READ` and recorded as evidence access |
| No append-only audit trail | `audit_records` table with application-enforced immutability, `/api/v1/audit/records`, and the Auditor role |
| Exports carried no manifest or hashes | Every completed export carries an SPDX-style manifest: schema version, record count, SHA-256 of the delivered bytes |
| No standard error envelope | Every failure returns `{"error": {code, message, request_id, details}}` with a stable code and a server-assigned request id |
| No pagination on any list endpoint | `limit`/`offset`/`sort`/`order` with a stable primary-key tiebreaker, and an organization-scoped `total` |
| No connector interface | `app/connectors/base.py` implements §5.6's protocol; `McpToolCatalogConnector` is a working reference implementation with §2.4's full declaration |
| No published event contract | `app/domain/gateway_events/contract.py` produces §5.7's envelope, carrying a safe summary and payload digest — never the payload |
| No MCP trust assurance corpus | The assurance suite compares both versioned tool catalogs and scores stable and changed capabilities. |
| No frontend OIDC login | Local credentials form backed by Keycloak, with authorization-code flow and PKCE for a configured external issuer |
| No live-browser UI proof | 32 Playwright specs, including 12 axe WCAG 2.2 AA audits across both themes, keyboard journeys and the phone layout |
| No dependency, secret or image scanning in CI | `pip-audit`, `npm audit`, `detect-secrets`, Trivy image scans and container smoke tests all gate every pull request |
| No SBOM or checksums | `scripts/generate_release_artifacts.py` emits an SPDX 2.3 SBOM, `sha256sum`-format checksums and a machine-readable manifest |
| OpenAPI export could drift from the application | `scripts/check_openapi_contract.py` fails CI on drift and on a breaking change within a major version |
| Traces could only go to stdout | `OTEL_EXPORTER_OTLP_ENDPOINT` switches every service to a batched OTLP exporter; `docker compose` ships a collector |
| Frontend dependencies were unpinned (`"latest"`) | Every dependency pinned to an exact version; CI uses `npm ci` |
