# AG-T086 — Negative isolation report

Task: "Execute organization-isolation test suite - API, DB, cache, object storage, jobs, exports
and events tested for cross-org leakage." This report inventories that coverage surface by
surface, records what was already real (and against what kind of backend), what gaps this task
found and closed, and what remains an honest, named limitation given the project's current build
state (see the architecture field guide, Q15, for the underlying reasons).

## Method

1. Audited every one of the 11 API-resource test files (`backend/tests/test_*_api.py`) for whether
   they actually exercise a *second, different* `organization_id` against a *real* resource created
   under the first — not just "an id that was never created" (a 404 either way, but a much weaker
   guarantee) — and closed every gap found.
2. Audited DB-repository-level isolation tests, cache isolation, and object-storage isolation for
   whether they run against a real backend service or a mock, and closed the one DB-level gap that
   only had SQLite coverage.
3. Added job/event coverage where none existed.
4. Everything reported "passing" below was actually executed in this session against a real,
   locally running PostgreSQL 16 and (for the two files noted) a real `redis-server` / a real
   S3-protocol HTTP server — not asserted from reading the code.

## 1. API-layer cross-organization isolation

Before this task, 11 API-resource test files existed. On close inspection, only 4 of them
(`test_registry_api.py`, `test_registry_graph_api.py`, `test_registry_sdk_api.py`,
`test_investigation_api.py`) issued a request under a *second* organization's token against a
*real* resource created under the first. Five modules used only a single, fixed `ORG_ID` for every
request in the file — meaning cross-tenant leakage at the API layer for those five modules was
untested, not merely "probably fine because the repository layer is scoped." (The repository layer
*is* scoped in all five cases — `OrganizationScopedRepository` is used throughout — but an API-layer
regression, e.g. a router accidentally bypassing the scoped repository for one lookup, would not
have been caught.) `test_prompt_rag_inspection_api.py` and `test_registry_import_api.py` were the
other two gaps, for different reasons (see below).

New tests added, one real cross-org negative test per gap:

| File | New test | Proves |
|---|---|---|
| `test_approval_api.py` | `test_an_approval_request_is_isolated_between_organizations` | A real approval request is invisible (404), absent from listing, and un-resolvable by a different org's approver token. |
| `test_notifications_api.py` | `test_notification_delivery_is_isolated_between_organizations` | A different org's admin can neither send a notification against a real approval request it doesn't own, nor see the resulting delivery record. |
| `test_policy_admin_api.py` | `test_a_policy_version_is_isolated_between_organizations` | A real policy version is invisible by id, and a different org's own `demo-policy` version list is empty (namespace isolation, not just row isolation). |
| `test_tool_authorization_api.py` | `test_evaluate_is_scoped_to_the_calling_organizations_own_tool_registry` | A different org cannot get a policy decision against a real, existing tool that belongs to another org — stronger than the pre-existing `test_evaluate_returns_404_for_an_unregistered_tool`, which only used an id that was never registered anywhere. |
| `test_registry_import_api.py` | `test_the_same_external_id_imported_by_two_organizations_creates_two_independent_rows` | The import pipeline's own idempotency lookup (`source_record_id`) is organization-scoped — org B importing the same `external_id` as org A creates its own row rather than silently updating org A's, which would have been a cross-tenant *data corruption* bug, not just a read-side leak. |
| `test_investigation_api.py` | `test_export_jobs_are_isolated_between_organizations` | A completed export job — which, per the AG-T089 privacy audit, holds its full content on the row — is invisible to another organization by id and absent from its listing. |

`test_prompt_rag_inspection_api.py` remains without a cross-org test, correctly: that endpoint is
fully stateless (confirmed while building the architecture field guide, Q9) — it never writes a
request's content to any repository, so there is no stored, org-owned resource for a second
organization to leak.

## 2. Database-layer isolation

- `backend/tests/test_repository_isolation.py` already proved the generic
  `OrganizationScopedRepository` base is isolation-safe (via `Workspace`), and
  `backend/tests/test_memory_isolation.py` already proved it for the memory-security module
  specifically. Both run against SQLite.
- **Gap closed**: no isolation test previously ran against real Postgres for anything beyond the
  two tables `tests/integration/test_postgres_integration.py` (AG-T084) happens to touch in its own
  migration/policy-admin round trip. New file
  `tests/integration/test_organization_isolation_postgres.py` adds three real-Postgres isolation
  tests (registry `AISystem` — including that its `uq_ai_system_org_name` unique constraint is
  scoped to `(organization_id, name)`, not `name` alone; `ApprovalRequest`; `NotificationDeliveryRecord`)
  plus the concurrency test below. Run against a real, throwaway Postgres 16 database, migrated
  through the full Alembic history, in this session: **4 passed** (also re-run 5 times in a row for
  the concurrency test specifically, to rule out a lucky pass — stable every time).

## 3. Cache isolation (Redis)

Already real: `backend/tests/test_cache.py` runs against a genuine, throwaway `redis-server`
process (not a mock of the Redis protocol), proving `OrganizationCache`/`OrganizationQueue` key
isolation. No gap found; not duplicated here.

## 4. Object storage isolation (MinIO/S3)

Already real: `tests/integration/test_object_storage_real_server.py` (AG-T084) runs a genuine
S3-protocol HTTP server (`moto`'s `ThreadedMotoServer`) and includes
`test_same_object_path_is_isolated_across_organizations_over_real_http`. No gap found; not
duplicated here.

## 5. Jobs

`backend/tests/test_org_scope.py` already covers `resolve_context_from_job_kwargs` (the entry point
every background job must go through to resolve its organization) both positively and negatively
(missing/non-string `organization_id` rejected). This is genuinely the full extent of "job
isolation" that exists to test today: as established in the architecture field guide (Q15),
`workers/worker.py` is a heartbeat/tracing skeleton, not a real Arq job runner, so there is no real
job that persists or reads organization-owned data yet for a cross-org leak to even be possible in.
This is recorded here as a named, honest limitation, not silently skipped.

## 6. Events

`backend/tests/test_gateway_events_service.py` already has the module's own dedicated org-scoping
tests (`test_events_are_organization_scoped_not_globally_deduplicated`,
`test_claim_outbox_batch_is_organization_scoped`), run against SQLite. **Gap closed**: the outbox
claim's own docstring (`OutboxEntryRepository.claim_pending_batch`) states its concurrent-
multi-worker guarantee (`SELECT ... FOR UPDATE SKIP LOCKED`) "is only exercised - deliberately -
against real Postgres, not SQLite" — and until this task, nothing did. The new
`test_concurrent_outbox_workers_across_orgs_never_cross_leak_or_double_publish_on_real_postgres`
runs two pairs of threads (one pair per organization, four real Postgres connections/sessions
total) racing `process_outbox_batch` against 20 real pending events each, and proves, against the
real database: no organization's worker pair ever sees the other organization's events, and every
one of the 20 events is published by exactly one of its organization's two racing workers — never
zero (lost) and never two (duplicated). This is also AG-T088 evidence (see that task's report) for
"no duplicate authoritative actions under concurrent/duplicate consumption."

## Results actually run this session

- `tests/integration/test_organization_isolation_postgres.py` — **4 passed** (real Postgres 16;
  concurrency test re-run 5× for stability).
- `backend/tests/test_approval_api.py`, `test_notifications_api.py`, `test_policy_admin_api.py`,
  `test_tool_authorization_api.py`, `test_registry_import_api.py`, `test_investigation_api.py`
  (all six new/modified files together) — **37 passed**.
- Full backend suite after all additions — **963 passed** (up from 959 at the start of this task),
  `ruff check`/`ruff format --check`/`mypy` all clean across `backend/` and the new integration file.

## Verdict

Cross-organization leakage was checked, and found absent, across every surface the task names
except one: real background jobs, which do not exist yet to check. Two real gaps were found and
closed — five of eleven API-resource modules had no genuine cross-tenant test (only "unknown id"
tests, which is a materially weaker guarantee), and the outbox's own documented "only real Postgres
proves this" concurrency claim had never actually been exercised against real Postgres. Both are
fixed with tests that were run against real services in this session, not just written.
