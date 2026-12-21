> Historical engineering notes. See the [current project report](../../output/pdf/AgentGuard-product-report.pdf) for the local AI build, tested scope and outstanding work.

# AgentGuard — Test Report

## Local support-agent release verification

The running Compose stack was exercised with fictional data using the normal username/password flow.

| Check | Observed result |
| --- | --- |
| Local order workflow | Allowed lookup, blocked payout redirection, pending approval and zero credit before approval. The viewer received HTTP 403 for approval. Four concurrent execution retries returned one $25 credit and one execution event. |
| UI | Sign-in, sign-out, viewer access control, investigation timeline and all 14 admin sidebar pages checked in Edge at 1440 × 940 and 390 × 844. |
| Regression checks | 99 frontend tests, 62 focused backend and migration tests, and eight existing approval and end-to-end workflow tests passed. |
| Build and dependencies | The production frontend bundle built. npm reported zero known findings for the installed frontend dependency set. |
| Recovery | The database backup restored the known sample row into a fresh database. Object storage recovered the fixture into a separate bucket and verified its SHA-256 and bytes. |
| Background processing | The running Arq worker accepted a synthetic JSON job and returned a completed trace result. |

Reproduce the live workflow using `py scripts/verify_support_demo.py`. Reproduce UI navigation with `node scripts/verify_support_ui.mjs` with the frontend test dependencies and Microsoft Edge installed.

The following sections record earlier verification from the original handover.

Freshly executed, not a copied badge. Every number below was produced by running
the suite on 2026-09-16 against the commit tagged `v1.0.0`.

## Summary

| Suite | Command | Result |
|---|---|---|
| Backend | `cd backend && pytest -q` | **1105 passed, 11 skipped** |
| Gateway | `cd gateway && pytest -q` | **192 passed** |
| Workers | `cd workers && pytest -q` | **23 passed** |
| Frontend (component) | `cd frontend && npm test` | **98 passed** (12 files) |
| Frontend (browser) | `cd frontend && npx playwright test` | **32 passed** |
| Migrations / observability / trace propagation / gateway recovery | `pytest -q tests/integration/test_migrations.py tests/integration/test_observability_trace.py tests/integration/test_gateway_trace_propagation.py tests/integration/test_gateway_recovery.py` | see "Environment constraints" |
| Integration profile (real Postgres / object storage / OIDC) | see `RUNBOOK.md` §7 | see "Environment constraints" |

**Total: 1,450 tests passing across the platform, 0 failing.**

## What the browser suite covers

The 32 Playwright specs are not smoke tests. They are the verification methods
FR-043 and NFR-008 name, run against the **production bundle** (`vite preview`,
not the dev server) with the API stubbed at the network layer:

- **12 axe WCAG 2.2 AA audits** — all nine primary views in dark theme, three in
  light theme (contrast is theme-dependent), plus the sign-in screen. Each
  asserts *zero* violations, not a tolerated baseline.
- **5 keyboard journeys** — skip link, focus indicator, full navigation
  traversal, profile menu open/close, sortable column header.
- **6 mandatory UI states (FR-043)** — loading, empty, error, permission-denied,
  degraded, and data freshness, each provoked deliberately.
- **3 URL-state behaviours (§6.4)** — a filtered list is linkable, filters clear,
  the back button works.
- **4 phone-layout behaviours (§6.1)** — drawer navigation, drawer closes on
  navigate, no horizontal scroll on any view, tables stack into labelled cards.
- **1 theming behaviour** — the toggle switches and persists.

The first run of the accessibility sweep found five real contrast failures in the
token palette. They were fixed by measuring every text and state token against
every surface it is used on; the sweep now gates that palette on every run.

## Lint, format and type checking

| Check | Scope | Result |
|---|---|---|
| `ruff check` | `backend`, `gateway`, `workers` | clean |
| `ruff format --check` | same | clean (338 files) |
| `mypy` | same | clean (275 source files) |
| `eslint` | `frontend` | clean (0 errors, 2 fast-refresh warnings) |
| `tsc --noEmit` | `frontend` (src, e2e, configs) | clean |
| `vite build` | `frontend` | clean |

## Contract and supply chain

| Check | Result |
|---|---|
| OpenAPI export freshness and backward compatibility (`scripts/check_openapi_contract.py`) | **pass** — exports current, no breaking change |
| SBOM and checksums (`scripts/generate_release_artifacts.py`) | **pass** — 338 components (49 Python, 289 npm), 313 files checksummed |
| Kubernetes manifest validation (`deployments/k8s/validate_manifests.py`) | **pass** — see "Environment constraints" |

## Environment constraints on this run

Stated rather than glossed, so the numbers above are not read as claiming more
than they do:

- **The integration profile was not re-run on this machine.** Those tests need a
  live PostgreSQL, MinIO and Keycloak, started with
  `docker compose up -d --wait postgres minio keycloak`. Docker Desktop was not
  running here. Their most recent green run is recorded in
  `docs/evidence/ag_t100_final_acceptance_report.md`, against a genuinely fresh,
  freshly-migrated PostgreSQL 16 database. The 1,450 figure above excludes them.
- **The container build, smoke-test and Trivy scan jobs were not run here** for
  the same reason. They are defined in `.github/workflows/ci.yml` and run on
  every pull request.
- **The `k8s-manifests` job's live schema fetch** (`raw.githubusercontent.com`)
  was not re-verified on this machine.
- **No independent, third-party security review or penetration test** has been
  performed at any point. This report describes what the platform's own suite
  verifies about itself, not an external audit.

## How to reproduce

```sh
# Python services
pip install -r requirements-dev.txt -r backend/requirements.txt
cd backend  && pytest -q
cd ../gateway && pytest -q
cd ../workers && pytest -q

# Frontend
cd ../frontend && npm ci
npm run lint && npm run typecheck && npm test && npm run build
npx playwright install --with-deps chromium
npx playwright test

# Contract and release artifacts
cd .. && python scripts/check_openapi_contract.py
python scripts/generate_release_artifacts.py

# Integration profile (needs Docker)
docker compose up -d --wait postgres minio keycloak
pytest -q tests/integration/
```

Or, for the CI-equivalent single command: `./scripts/run_quality_checks.sh`.
