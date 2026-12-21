# ADR-0005: Async Worker Framework Choice

Status: Accepted

## Context

Spec §7.1 allows Celery, RQ, Arq, or an approved equivalent for long-running work (registry sync,
RAG scanning, bulk import/export, report generation, correlation/assurance jobs — spec §9.1).
Jobs must be idempotent/deduplicated, must checkpoint progress, must move poison jobs to a visible
dead-letter state, and must support cancellation where technically possible.

## Decision

- Use **Arq** (asyncio-native, Redis-backed) rather than Celery. Rationale: the rest of the
  mandatory stack (FastAPI, SQLAlchemy 2.x async) is asyncio-native; Arq avoids running a separate
  sync worker model and threading model alongside it, which is one less moving part for a solo
  developer to operate and debug. This is an implementation choice within the spec's explicitly
  allowed set, not a deviation.
- Every job payload includes `job_id`, `organization_id`, `type`, `status`, `progress_percent`,
  `requested_by`, `correlation_id`, `result_ref`, `safe_error_code`, `attempt_count` — matching
  Appendix B's reference job schema exactly, so the jobs API contract is spec-compliant from the
  first job implemented.
- Retries are bounded per error class: transient (Redis/DB/provider timeout) → bounded
  exponential backoff with jitter; permanent (auth/schema/validation) → fail immediately to a
  dead-letter state with a safe error code, never silently retried forever (spec §9.1).
- Long jobs checkpoint progress into their job row so a worker restart resumes rather than
  restarting from zero, and support cooperative cancellation via a Redis-backed cancel flag checked
  between checkpoints.

## Consequences

- One worker framework for all background jobs across all eleven modules keeps operational
  surface small — one dashboard, one retry policy, one dead-letter mechanism to build and test
  once (AG-T088 fault-injection tests exercise this single mechanism, not eleven separate ones).

## Gateway / policy / event compatibility impact

None — worker framework choice is explicitly open per spec §7.1 and does not affect the API,
gateway, or event contracts.

## Rollback

If Arq proves insufficient (e.g. a needed feature only Celery has), swapping frameworks affects
only `workers/` internals; the job schema (Appendix B) and job-status API are the actual contract
and would not need to change.
