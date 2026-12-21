> Historical engineering notes. See the [current project report](../../output/pdf/AgentGuard-product-report.pdf) for the local AI build, tested scope and outstanding work.

# AgentGuard — Admin Guide

Audience: whoever operates an AgentGuard deployment day to day - configuring it, managing users and
roles, running the acceptance seed, and reading the assurance/coverage reports it produces about
itself.

## 1. Roles and RBAC

AgentGuard defines six canonical project roles (`app.security.roles.ProjectRole`), independent of
whatever an identity provider calls them (`_REALM_ROLE_MAP` maps OIDC realm role names onto these
six — only this one table needs to change if a future OIDC provider names roles differently). They
correspond one-to-one with the six minimum roles the specification names in §8.2:

| Spec role (§8.2) | `ProjectRole` | Permissions | Typical use |
|---|---|---|---|
| Read Only | `viewer` | read | Browse the registry and findings |
| Analyst/Engineer | `analyst` | read | Investigate alerts and incidents; explicitly no policy edits or approvals |
| Operator/Responder | `approver` | read, approval | Review and approve/deny high-risk actions, run sandbox previews |
| Auditor/Reviewer | `auditor` | read, **audit_read** | Read the append-only audit trail and evidence payloads; change nothing |
| Project Admin | `admin` | read, policy_edit, approval, connector_admin, action_execution, audit_read | Full administrative access within one organization |
| Organization Admin | `organization_admin` | all of the above, plus **organization_admin** | The elevated role §8.1 requires for cross-organization operations |

Two separations are deliberate and worth preserving in any future edit to this table:

- **`audit_read` is not implied by `read`.** The audit trail records everyone's activity across every
  module, so being able to read a registry must not implicitly grant it. The Auditor role exists so
  that someone can review an administrator's actions without being able to perform them.
- **Project Admin does not hold `organization_admin`.** §8.1 requires cross-organization work to go
  through "an explicit elevated role"; if the ordinary admin already had it, that requirement would
  be satisfied only on paper. `backend/tests/test_permissions.py` asserts both properties, so a
  change to the matrix fails the build rather than passing quietly.

Every API endpoint's required permission is visible directly in its own router module
(`backend/app/api/v1/*.py`) via `require_permission(Permission.X)`.

### Enforcing audit immutability at the database

`audit_records` is append-only, enforced in the application by SQLAlchemy `before_update` and
`before_delete` guards that raise `AuditImmutableError`. Add the complementary database-level
control when provisioning a production deployment, so the rule holds even against a bug or a direct
connection:

```sql
REVOKE UPDATE, DELETE ON audit_records FROM agentguard_app;
```

Keep `INSERT` and `SELECT`. Retention deletion, when it is implemented, should run as a separate
role with a documented, audited purpose — not by granting the application `DELETE`.

## 2. Configuration

All configuration is environment-variable-driven (`backend/app/core/config.py`,
`gateway/app/core/config.py`, `workers/settings.py`; `.env.example` at the repo root is the
authoritative list with inline comments). The variables that matter most operationally:

- `HIGH_RISK_ACTIONS_ENABLED` (default `false`) - the master kill-switch for any real high-risk tool
  execution. Ships disabled by default (per the repository template's own safety requirement); there
  is currently no real invocation path this flag gates in production use, since AgentGuard has no
  real tool runtime (see `KNOWN_LIMITATIONS.md`) - it exists as the documented, wired-up control
  point for when one is added.
- `SANDBOX_ACTIONS_ENABLED` (default `true`) - governs whether sandbox/dry-run previews
  (`POST /approvals/{id}/sandbox`) may run.
- `FAIL_CLOSED_HIGH_RISK` (default `true`) - the platform's documented default posture: an
  unrecognized or ambiguous high-risk situation should block, not allow.
- `OIDC_ISSUER_URL` / `OIDC_CLIENT_ID` / `OIDC_API_AUDIENCE` - point at the identity provider. The
  bundled dev stack ships a real Keycloak realm import
  (`deployments/keycloak/agentguard-dev-realm.json`) with four demo users, one per role
  (`demo-viewer` / `demo-analyst` / `demo-approver` / `demo-admin`, password `demo-change-me`), all
  in the same demo organization (`11111111-1111-4111-8111-111111111111`) - useful for local
  exploration and for every fixture/test in this repo that references that same organization id.
- `SDK_REGISTRATION_SECRET` - the shared HMAC secret an AI application/agent without an
  OIDC client-credentials token signs its `POST /api/v1/registry/sdk/register` request with
  (AG-T021).
- `EVIDENCE_RETENTION_DAYS` / `EXPORT_RETENTION_HOURS` - retention windows for investigation
  evidence and generated export jobs (AG-T073-T080).

Change every default secret (`OBJECT_STORE_ACCESS_KEY`/`_SECRET_KEY`, `SDK_REGISTRATION_SECRET`,
Keycloak client secrets) before any non-local deployment - the shipped values are development
placeholders, not production credentials.

## 3. Seeding an acceptance/demo environment

`scripts/seed_acceptance_environment.py` (AG-T093) idempotently seeds one of every governed entity
type - an AI system, agent, agent session, MCP server, tool (with a risk profile), an ingested RAG
document, an activated policy version, and a full approval/sandbox/execution-token cycle - into the
demo organization. Safe to re-run: re-seeding an already-seeded environment is a no-op, not a
duplicate.

```sh
export AGENTGUARD_DB_URL=postgresql+psycopg://agentguard:agentguard@localhost:5432/agentguard
python scripts/seed_acceptance_environment.py            # seed (or confirm already seeded)
python scripts/seed_acceptance_environment.py --verify-only   # check without writing
```

## 4. Reading assurance runs and control coverage

`POST /api/v1/investigation/assurance-runs` (AG-T077) runs every module's safe-fixture corpus
(prompt injection, RAG integrity, output DLP, tool authorization, memory isolation) against the
platform's real detection logic and persists one frozen, versioned result -
`GET /api/v1/investigation/assurance-runs` lists prior runs, and
`GET /api/v1/investigation/coverage` (AG-T078) scores current control coverage from the most recent
one. This is the platform's own self-check that its rule sets still produce the expected outcome on
every named fixture case - worth re-running after any policy rule-set version bump, per
ADR-0003's "a rule-set change requires a version bump and a regression fixture run" requirement.

## 5. Investigation, findings and exports

The investigation module (AG-T073-T080) correlates findings into incidents, and can export a
redacted incident report as CSV, JSON, or PDF (`POST /api/v1/investigation/incidents/{id}/exports`)
for handoff outside the platform. `docs/evidence/ag_t089_privacy_secret_audit.md` documents what is
and is not redacted in these exports today.

## 6. MCP trust management

`PATCH /api/v1/registry/mcp-servers/{id}` moves an MCP server's `trust_state` through its legal
lifecycle (`untrusted -> trusted -> {restricted, provisional} -> revoked`, revocation terminal - see
`app.domain.mcp_trust.transitions`). `POST /api/v1/tool-authorization/change-alert` is what an
operator (or a monitoring integration polling a real MCP server's tool catalog) calls whenever a
tool's schema/description is re-observed, to detect drift and automatically downgrade trust per the
versioned policy in `app.policies.mcp_trust.downgrade_rules` - see
`docs/evidence/ag_t096_mcp_trust_change_detection_report.md` for a full real worked example.
