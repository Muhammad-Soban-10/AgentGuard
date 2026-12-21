# ADR-0004: Storage Choices

Status: Accepted

## Context

The mandatory stack (spec §7.1) fixes PostgreSQL 16+ as the authoritative database, Redis 7+ for
cache/coordination only (never authoritative), and S3-compatible/MinIO for evidence/report/export
object storage. Every organization-owned row, cache key and object path must carry
`organization_id` and pass negative isolation tests (spec §8.1).

## Decision

- PostgreSQL via SQLAlchemy 2.x + Alembic is the single source of truth for all fourteen canonical
  entities (spec §5.1) and all decisions/approvals/alerts/traces. No security-relevant state is
  ever stored only in Redis.
- Redis is used for: rate limiting, distributed locks, short-lived session/token caches, Celery/RQ
  broker, and job-progress pub/sub. Redis loss must degrade (temporarily pause queues/cache) but
  never corrupt or lose authoritative records (spec §9.4) — enforced by never writing
  authoritative state to Redis in the first place, so there is nothing to lose.
- Object storage (MinIO locally, S3-compatible in production) holds evidence bundles, generated
  reports, and large exports, referenced from Postgres rows by object path + SHA-256 hash — raw
  content is never inlined into a database row or a local filesystem path (spec §4.10).
- Every repository method that touches Postgres, every Redis key, and every object path is
  constructed through a shared `OrganizationScope` helper (`backend/app/core/org_scope.py`) that
  prefixes/filters by `organization_id` by construction, so a developer cannot accidentally write
  an unscoped query — this is what AG-T009's isolation tests actually verify.

## Consequences

- All fourteen canonical entities share one base ORM mixin (id: UUID, organization_id, timestamps,
  source_record_id, evidence_refs, version) matching spec §5.3's mandatory common fields, reducing
  per-module modeling work.
- Because Redis never holds authoritative state, a Redis flush during development/testing is
  always a safe, non-destructive action — useful for a solo dev iterating quickly.

## Gateway / policy / event compatibility impact

Implements spec §8.1 organization isolation and §5.3 common fields as written; no deviation.

## Rollback

None needed at the storage-technology level — Postgres/Redis/S3-compatible are fixed by the
mandatory stack and are not open to solo substitution without a written change request (launch
guide §12).
