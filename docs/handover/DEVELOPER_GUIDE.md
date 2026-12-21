> Historical engineering notes. See the [current project report](../../output/pdf/AgentGuard-product-report.pdf) for the local AI build, tested scope and outstanding work.

# AgentGuard — Developer Guide

Audience: an engineer building or extending AgentGuard.

## 1. Repository layout

```
backend/     FastAPI service - the security/governance API (registry, prompt/RAG defense, tool
             authorization, approval, investigation, policy admin, notifications). Real production
             code and its tests live side by side under app/ and tests/.
gateway/     FastAPI proxy service - sits in front of an AI application's model calls, enforcing
             body-size limits, streaming buffering, event validation, and per-organization client
             authorization.
workers/     A minimal background-job/heartbeat process (see KNOWN_LIMITATIONS.md - this one never
             grew past its starter scaffolding).
frontend/    React + TypeScript single-page app, one tab per backend module.
database/    Alembic migrations (the single source of truth for schema; see MIGRATIONS.md).
docs/adr/    Architecture Decision Records - read these before touching a module boundary.
docs/evidence/  One report per completed task (AG-T0xx) with real captured output, not just
             descriptions - the actual history of how each piece of this platform was verified.
deployments/ Kubernetes manifests, Keycloak realm import, hardened container Dockerfiles.
fixtures/    Every safe, synthetic fixture corpus every module's tests and assurance suite run
             against - see fixtures/README.md.
scripts/     Operational scripts: quality-check runner, backup/restore, acceptance-environment seed,
             k8s manifest validator, gateway proxy benchmark.
tests/integration/  Tests that need a genuinely running dependency (real Postgres, a real
             S3-protocol server, real Keycloak) rather than an in-process fake.
```

## 2. The layering convention (ADR-0001)

Every module (registry, prompt_defense, rag_ingestion, tool_authorization, approval, mcp_trust,
memory_security, output_validation, investigation, policy_admin, notifications) follows the same
four-layer shape:

1. **`app/domain/<module>/`** - pure logic and pydantic models. No I/O, no database session. This is
   where rules, classifiers, and decision tables live, and where almost all of a module's unit
   tests target directly.
2. **`app/repositories/<module>_repository.py`** - thin, organization-scoped data access
   (`OrganizationScopedRepository`, AG-T005) - a cross-table reference is always a bare `Uuid`
   column, never a SQLAlchemy `ForeignKey`, by deliberate convention (enforced at the service layer,
   not the database) so modules stay independently deployable/testable.
3. **`app/services/<module>_service.py`** - orchestration: the one place a domain function's pure
   decision meets persistence and other modules' services. This is ADR-0001's designated "thin
   glue" layer - if you find yourself putting a decision *rule* here, it probably belongs one layer
   down in `domain/`.
4. **`app/api/v1/<module>.py`** - FastAPI routers, one HTTP method per service call, RBAC applied via
   `require_permission(Permission.X)`. Routers stay thin by design; a router should never contain
   business logic a service or domain function should own.

Read an existing module end to end (e.g. `tool_authorization`) before adding a new one - the shape
is deliberately repetitive across modules so any one of them is a template for the next.

## 3. Local development

```sh
cp .env.example .env
docker compose up --build         # postgres, redis, minio, keycloak, fixture-server, api, gateway,
                                   # worker, frontend all come up together
```

Health checks: `http://localhost:8000/health/live` (backend), `http://localhost:8010/health/live`
(gateway), `http://localhost:5173` (frontend), `http://localhost:8080` (Keycloak),
`http://localhost:9001` (MinIO console), `http://localhost:8081` (fixture server).

Running tests without the full compose stack: most of `backend/`, `gateway/`, and `workers/` tests
run against SQLite/in-process fakes and need nothing external. `tests/integration/` needs the real
services (`docker compose up -d --wait postgres minio keycloak`) - every file in it skips gracefully
with a `docker compose up -d ...` hint if the service it needs isn't reachable, rather than failing
hard.

## 4. The quality gate

`scripts/run_quality_checks.sh` is the exact local mirror of `.github/workflows/ci.yml` - lint
(`ruff check`), format check (`ruff format --check`), type check (`mypy`), and tests, per service,
plus the migration round-trip, the observability/gateway-trace-propagation/gateway-recovery fixture
tests, the integration-profile bucket, the k8s manifest validator, and the full frontend
lint/typecheck/test/build. Run it before opening any PR. `TEST_REPORT.md` in this folder is a real,
current snapshot of what it reports.

## 5. Extending the policy engines

Every module's policy/classification table (`policy_engine.py`, `conflict_resolution.py`,
`destination_policy.py`, `downgrade_rules.py`) is a small, explicit, versioned Python data structure
- deliberately not YAML/JSON-loaded rules, on the judgment that at this scale a reviewable in-module
table is simpler than externalized rule files would be (a documented deviation from ADR-0003's
original "rule sets are versioned data... loaded and validated at startup" language - see that
ADR's own Rollback clause, which explicitly allows a module to diverge from the shared kernel shape
if its own decision shape needs it). Any change to one of these tables **must** bump its own
`..._VERSION` constant and be accompanied by a regression fixture run - every existing rule table
has a dedicated test asserting its version string, precisely so a silent, unversioned rule change
fails CI.

## 6. Adding a migration

```sh
cd backend  # alembic.ini's script_location resolves relative to the repo root; run from anywhere
            # but always pin script_location absolutely in test code (see any tests/integration/
            # test's migrated_db_url fixture for the pattern)
alembic revision --autogenerate -m "add <thing>"
```

Verify the new migration both directions against a real Postgres (`upgrade head`, `downgrade -1`,
`upgrade head` again) - `tests/integration/test_migrations.py` does exactly this against a fresh
throwaway database and is the test to extend when a migration adds a new table. See `MIGRATIONS.md`
for the full, current real chain.
