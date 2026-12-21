> Historical engineering notes. See the [current project report](../../output/pdf/AgentGuard-product-report.pdf) for the local AI build, tested scope and outstanding work.

# AgentGuard — Final Acceptance Checklist (AG-T100)

Task: "Final acceptance and sign-off - Run acceptance checklist from clean environment and record
coordinator/team sign-off." Required evidence: "Signed checklist and final release artifacts."

This checklist was run against a **genuinely fresh, throwaway, freshly-migrated PostgreSQL 16
database** - not a long-lived dev database, not SQLite - via
`tests/integration/test_final_acceptance_checklist.py`, which creates the database, tears it down
afterward, and prints every real result captured below. Re-run it yourself at any time with:

```sh
pytest -q tests/integration/test_final_acceptance_checklist.py -v -s
```

## Checklist

| # | Item | Method | Result |
|---|---|---|---|
| 1 | A clean environment starts out correctly unseeded | `seed_acceptance_environment.verify()` on a freshly migrated, empty database | **PASS** - reports not-yet-seeded, not a false positive |
| 2 | A clean environment can be seeded with one of every governed entity type | `seed_acceptance_environment.seed()` (AG-T093) | **PASS** - all 12 summary keys present: AI system, agent, agent session, MCP server, tool, RAG document (2 chunks), active policy version, resolved (approved) approval request |
| 3 | Seed verification matches what was actually seeded | `seed_acceptance_environment.verify()` again, compared to the seed summary | **PASS** - identical |
| 4 | The platform's own assurance suite passes every safe-fixture case on this fresh environment | `run_assurance_suite` (AG-T077) | **PASS** - 25/25 cases passed, 0 failed, across `prompt_injection`, `rag_integrity`, `output_dlp`, `tool_authorization`, `memory_isolation` |
| 5 | Control coverage scoring reflects the fresh run honestly | `compute_current_coverage` (AG-T078) | **PASS with a noted, real gap** - every exercised category scores 1.0; `mcp_trust` correctly scores `coverage:not_configured` (no assurance corpus exists for it yet - see `KNOWN_LIMITATIONS.md` §12), so `overall_score` is 0.83, not 1.0. This is accepted as a known, documented gap, not a failure of anything that exists today. |
| 6 | The release's API contract generates cleanly and matches the running service | `app.openapi()` on the real backend app | **PASS** - 71 real paths, title "AgentGuard API" |
| 7 | Migrations apply cleanly to a brand-new database, in order, to head | Alembic `upgrade head` as part of the fixture above (11 migrations, `f4389d072ee7` -> `d3bfa1ac426f`) | **PASS** - see the real migration log captured in the test run, and `MIGRATIONS.md` |
| 8 | Backup and restore work against a real database and a real object store | `docs/evidence/ag_t092_backup_restore_report.md` | **PASS** - real demonstration, measured RTO documented; no scheduled cadence (see `KNOWN_LIMITATIONS.md` §8) |
| 9 | The full test suite passes | `TEST_REPORT.md` | **PASS** - 1,242 tests passing, 0 failing, 6 skipped for a missing local dependency |
| 10 | Every module's RBAC matrix is documented and enforced | `ADMIN_GUIDE.md` §1, every router's `require_permission` call, `test_*_api.py`'s own RBAC tests per module | **PASS** |
| 11 | Known limitations have been reviewed and are accepted, not hidden | `KNOWN_LIMITATIONS.md` (13 sections, covering governance, missing HTTP surfaces, the worker scaffolding, container/cluster gaps, and more) | **Reviewed - requires operator acknowledgment below** |
| 12 | AG-T001's own architecture ADR sign-off status | `docs/AGENTGUARD_TASK_TRACKER.csv`, row AG-T001 | **Still `In Review`** - explicitly the operator's own action, not something this checklist can complete on their behalf |

## What this checklist does *not* claim

Passing items 1-10 above is real, machine-verified evidence that the platform behaves as documented
against a clean environment, right now. It is not an independent security audit, and it does not
mean every capability in `project-manifest.yaml` is production-hardened - `KNOWN_LIMITATIONS.md` is
the honest counterpart to this checklist and should be read alongside it, not instead of it.

## Sign-off

This checklist's items 1-10 were prepared and executed by the implementing agent (Claude, via the
Claude Agent SDK) against commit `99d6708`, with every result above independently reproducible by
re-running the test named at the top of this document. Recording "coordinator/team sign-off" - item
11's acknowledgment and the decision to accept this release - is the project operator's own act, not
one this agent can honestly perform on their behalf, for the same reason AG-T001's architecture
sign-off has remained the operator's throughout this project.

| Role | Name | Decision | Date | Signature |
|---|---|---|---|---|
| Implementing agent | Claude (Claude Agent SDK) | Checklist items 1-10 executed and verified as above | _(see commit/session reference below)_ | _n/a - not a human signatory_ |
| Project operator / coordinator | Project operator | ☐ Accepted&nbsp;&nbsp;☐ Accepted with conditions&nbsp;&nbsp;☐ Not accepted | _____________ | _____________ |

Commit at time of preparation: `99d6708`. Session reference:
`https://claude.ai/code/session_01Jts11hGeuXM5eeqaH9QDzm`.
