> Historical engineering notes. See the [current project report](../../output/pdf/AgentGuard-product-report.pdf) for the local AI build, tested scope and outstanding work.

# AgentGuard — Handover Folder (AG-T099)

Task: "Complete documentation and release package - Admin/user/developer/runbook, OpenAPI,
migrations, test reports, release manifest and known limitations." Required evidence: "Handover
folder review."

This folder is the single place an operator (or a new engineer) can start reading to understand
what AgentGuard is, how to run it, how it is built, what to do when something breaks, and - just as
importantly - exactly what it does *not* yet do. Every document here is written from the real,
current state of the codebase (grounded in the code and the 98 preceding tasks' own evidence
reports under `docs/evidence/`), not from the original spec's aspirations.

## Contents

| Document | Audience | What it covers |
|---|---|---|
| [`ADMIN_GUIDE.md`](ADMIN_GUIDE.md) | Operator / platform admin | Roles and RBAC, environment configuration, the demo Keycloak realm, enabling/disabling high-risk actions, running the seed script, reading assurance runs |
| [`USER_GUIDE.md`](USER_GUIDE.md) | Analyst / approver / viewer | What each module does day to day: the approval queue, investigation/findings, policy admin, registry browsing |
| [`DEVELOPER_GUIDE.md`](DEVELOPER_GUIDE.md) | Engineer extending the platform | Repository layout, the domain/service/repository/API layering (ADR-0001), how to add a module, local dev setup, the quality gate |
| [`RUNBOOK.md`](RUNBOOK.md) | On-call / operator | Health checks, common failure modes and their fixes, backup/restore, how to roll a migration forward or back |
| [`MIGRATIONS.md`](MIGRATIONS.md) | Engineer / DBA | The full, real Alembic migration chain, in order, with what each one adds |
| [`TEST_REPORT.md`](TEST_REPORT.md) | Reviewer | Real, freshly-run test counts for every service, as of this release |
| [`RELEASE_MANIFEST.md`](RELEASE_MANIFEST.md) | Reviewer / release manager | Version, commit, capability list, what's included, what isn't |
| [`KNOWN_LIMITATIONS.md`](KNOWN_LIMITATIONS.md) | Everyone | Every real, honest gap this project has surfaced across all 100 tasks, in one place |
| [`ACCEPTANCE_CHECKLIST.md`](ACCEPTANCE_CHECKLIST.md) | Project operator | The final acceptance checklist, run against a genuinely clean environment, with a sign-off section for the operator |
| [`openapi.backend.json`](openapi.backend.json) | Engineer / API consumer | The real OpenAPI 3.1 document generated directly from the running backend FastAPI app (71 real paths) |
| [`openapi.gateway.json`](openapi.gateway.json) | Engineer / API consumer | The real OpenAPI 3.1 document generated directly from the running gateway FastAPI app (6 real paths) |

## How to regenerate the OpenAPI exports

Both files are generated directly from the real, importable FastAPI app objects - never hand-written
- so they can never drift from what the running service actually serves:

```sh
cd backend && python -c "import json; from app.main import app; json.dump(app.openapi(), open('../docs/handover/openapi.backend.json', 'w'), indent=2, sort_keys=True)"
cd gateway && python -c "import json; from app.main import app; json.dump(app.openapi(), open('../docs/handover/openapi.gateway.json', 'w'), indent=2, sort_keys=True)"
```

Both services also serve this same document live at `/api/v1/openapi.json` (backend) and the
FastAPI default `/openapi.json` (gateway) when running, with interactive docs at `/api/docs` and
`/gateway/docs` respectively.
