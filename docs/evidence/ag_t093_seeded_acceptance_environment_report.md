# AG-T093 — Seeded acceptance environment report

Task: "Create final seeded acceptance environment - Deterministic AI app, model, agent, RAG, MCP,
policy and sandbox fixtures." Required evidence: "Fresh-environment startup and seed verification."
This report covers the new seed script, the real end-to-end demonstration run against a fresh
Postgres instance (twice, to prove idempotency), the automated test coverage added for it, and what
"seed verification" means and how it's satisfied.

## 1. What was built

**`scripts/seed_acceptance_environment.py`** — a deterministic seed script that creates exactly one
of every governed entity type this platform tracks, wired together as a connected graph rather than
eight unrelated rows: an `AISystem`, an `AgentRegistryEntry` (owned by that AI system), an
`AgentSession` (for that agent), an `McpServerRegistryEntry`, a `ToolRegistryEntry` (exposed by that
MCP server), a RAG document ingestion (`ProvenanceRecord` + two `ContextChunk`s, ACL-scoped to the
seeded agent), an active `PolicyVersion` (imported from this repo's own
`fixtures/policies/policy_v1.json`, reusing it as the single source of truth rather than duplicating
its content inline), and a fully resolved `ApprovalRequest` — sandbox-previewed, then approved —
covering the "sandbox" fixture the task names explicitly.

Every entity is created through the same real service-layer functions (`app.services.*`) the API
routers themselves call — `registry_service.create_ai_system`, `create_agent_registry_entry`,
`create_mcp_server_registry_entry`, `create_tool_registry_entry`; `agent_sessions_service.
create_session`; `rag_ingestion_service.ingest_document`/`ingest_chunks`; `policy_admin_service.
import_policy_version`/`activate_policy_version`; `tool_authorization_service.create_risk_profile`/
`authorize_tool_action`; `approval_service.create_approval_request`/`record_sandbox_execution`/
`approve_request` — never by hand-crafting ORM rows. A fresh environment this script seeds is
therefore indistinguishable, at the data layer, from one built up through normal product use.

Uses the fixed demo organization id `11111111-1111-4111-8111-111111111111` — already the de facto
standard across this repository's dev/test fixtures (`backend/tests/conftest.py`'s
`DEMO_ORGANIZATION_ID`, `deployments/keycloak/agentguard-dev-realm.json`'s dev realm,
`gateway/app/core/config.py`'s dev client config, and a dozen backend test files), so a freshly
seeded environment lines up with the dev Keycloak realm's organization claim and the gateway's dev
client with no extra configuration required.

**Deterministic approval-eligibility choice, stated explicitly**: the seeded tool call uses
`SideEffectClass.EXTERNAL_EFFECT` with a `ToolRiskProfile.reversible=True` — the one baseline-table
combination in `app.domain.tool_authorization.policy_engine._BASELINE_TABLE` that resolves to
`PolicyAction.APPROVAL` without depending on the classification layer's escalation logic (sensitive
values, impact keywords, external destinations). That keeps the seeded approval request's existence
deterministic across runs regardless of argument content, rather than relying on a keyword match
that a future edit to the seeded argument payload could silently break.

## 2. Idempotency — the actual mechanism, not just a claim

Every entity with a real natural key is looked up before being created: `AISystem`/
`AgentRegistryEntry`/`McpServerRegistryEntry`/`ToolRegistryEntry` by name (each has a real
`UniqueConstraint(organization_id, name)`), the `AgentSession` by `(agent_id, task)` (no DB
constraint exists for sessions, so this is an application-level natural key chosen for the seed
script), the RAG document via `ingest_document`'s own built-in `(data_source_id, external_ref)`
idempotency, the policy version via `get_active_policy_version(policy_id)`, and the approval request
by `correlation_id`. A second run finds every one of these and creates nothing new — see the real
run output below. A request that was left `PENDING` by an interrupted prior run (process died
between `create_approval_request` and `approve_request`) is also handled: the script detects the
pending state and finishes resolving it rather than leaving a dangling row or trying to create a
duplicate request for the same correlation id.

## 3. Fresh-environment startup and seed verification — the real demonstration

Ran against three real, throwaway Postgres 16 databases (via ad hoc `CREATE DATABASE`/
`DROP DATABASE`, the same pattern `tests/integration/test_backup_restore.py` established for
AG-T092), not a mock:

**Run 1 — fresh environment, migrate + seed.** `python scripts/seed_acceptance_environment.py`
against a brand-new database ran all eleven Alembic migrations to head, then created all eight
entities:

```
{
  "organization_id": "11111111-1111-4111-8111-111111111111",
  "ai_system_id": "da91087d-4957-4b83-92ee-fd38813a59db",
  "agent_registry_entry_id": "2ab26ccc-6326-433c-a11d-53cf3c5e95cb",
  "agent_session_id": "e93b9c7a-8ce5-4b50-ace1-217596f3cac8",
  "mcp_server_registry_entry_id": "73aa9ca3-151d-4e96-a0a4-2520065a71c2",
  "tool_registry_entry_id": "952793f3-ba43-44eb-bf73-26d6fa4d1443",
  "rag_provenance_record_id": "848778eb-01c5-4228-bbd1-298cb0d20ee1",
  "rag_chunk_count": 2,
  "policy_id": "demo-policy",
  "policy_active_version": 1,
  "approval_request_id": "636591ae-9993-48f4-9a93-e4a55cfbd88d",
  "approval_status": "approved"
}
```

**Run 2 — idempotency proof.** Re-running the identical command against the *same, already-seeded*
database produced byte-for-byte the same JSON — every UUID identical, `rag_chunk_count` still 2, no
duplicate rows created. This is the direct evidence for "verify the seed script is
idempotent/re-runnable," not an inference from reading the code.

**`--verify-only` — the seed-verification flag itself.** Against the already-seeded database,
`--verify-only` printed the same summary and exited `0` with `OK: all AG-T093 acceptance fixtures
verified present`. Against a second, freshly migrated-but-never-seeded database, it correctly printed
`FAIL: one or more AG-T093 acceptance fixtures are missing` and exited `1` — the negative case was
run and confirmed, not assumed to work from the positive case alone.

## 4. Automated test coverage

New file `tests/integration/test_seed_acceptance_environment.py`, three tests, all run against a
real throwaway migrated Postgres database (same fixture pattern as AG-T092's integration test):

1. `test_a_freshly_migrated_database_reports_as_not_yet_seeded` — `verify()` returns `None` against
   a database that has been migrated but never seeded (the honest negative case).
2. `test_seeding_a_fresh_environment_creates_one_of_every_governed_entity_type` — `seed()` returns a
   summary containing every required key, the active policy version is `1`, the approval status is
   `"approved"`, and two RAG chunks exist; a subsequent `verify()` call against the same database
   returns an identical summary.
3. `test_re_seeding_an_already_seeded_environment_is_idempotent_not_duplicating` — calls `seed()`
   twice against the same database and asserts the two summaries are exactly equal, the same
   property demonstrated manually in section 3, now captured as a regression test rather than a
   one-time manual run.

```
$ pytest tests/integration/test_seed_acceptance_environment.py -v
tests/integration/test_seed_acceptance_environment.py::test_a_freshly_migrated_database_reports_as_not_yet_seeded PASSED
tests/integration/test_seed_acceptance_environment.py::test_seeding_a_fresh_environment_creates_one_of_every_governed_entity_type PASSED
tests/integration/test_seed_acceptance_environment.py::test_re_seeding_an_already_seeded_environment_is_idempotent_not_duplicating PASSED

3 passed in 3.45s
```

All three passed on the first run.

## 5. Verification

- `ruff check` / `ruff format --check` / `mypy` — all clean on both new files (one `ruff` fix
  applied and re-verified: `SIM105`, replacing a `try`/`except ApprovalNotPendingError`/`pass` with
  `contextlib.suppress`).
- Wired into `scripts/run_quality_checks.sh`'s and `.github/workflows/ci.yml`'s `integration-profile`
  stanza/job (lint, format-check, mypy, and pytest all now include both new files) — applied
  proactively, following the same discipline established across AG-T090/T091/T092's evidence: a new
  `tests/integration/` file that never gets wired into CI is a real, previously-found gap in this
  project, not a hypothetical one.
- Both throwaway demonstration databases used for the manual run were dropped after use; no residual
  state was left on the shared Postgres instance.

## Verdict

"Deterministic AI app, model, agent, RAG, MCP, policy and sandbox fixtures" is delivered as one
seed script that creates all eight fixture types through the platform's own real service layer, and
"fresh-environment startup and seed verification" is delivered as three separate pieces of evidence:
a real from-scratch run against a freshly migrated database, a real second run proving idempotency
byte-for-byte, and a `--verify-only` mode exercised against both a seeded and an unseeded database
with the correct pass/fail result in each case — plus an automated integration test suite that
captures all of this as a repeatable regression check rather than a one-time manual demonstration.
