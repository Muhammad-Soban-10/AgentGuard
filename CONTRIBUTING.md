# Contributing to AgentGuard (solo operating rules)

This repository is developed solo (one agent-developer, one operator/reviewer), but follows the
same change-control discipline the project specification requires of a team, per the Independent
Project Engineering Standard and the AgentGuard Team Launch Guide §8/§12. Evidence of following
this process is itself part of the acceptance criteria (spec Appendix D).

## Branching

- `main` is protected in spirit: every task's work happens on a short-lived branch, even solo,
  named `feature/AG-T###-short-name`, `fix/AG-T###-short-name`, or `chore/AG-T###-short-name`.
- Merge to `main` only after the branch's own quality checks pass (`scripts/run_quality_checks.sh`).
- Don't let a branch touching the gateway envelope, policy engine, or event schema live more than
  a day or two unmerged — those are the highest-blast-radius contracts in the system.

## Commits and PRs (or PR-equivalent review notes, solo)

- Commit/PR title starts with the relevant task ID: `AG-T0NN: short description`.
- The commit/PR body states: requirement addressed, implementation summary, tests added, and
  where the acceptance evidence lives (path to test output, trace, or report).
- Every task is marked complete in `docs/AGENTGUARD_TASK_TRACKER.csv` only when its `Required
  Evidence` column's condition is actually met — not when code merely exists.

## What requires extra care

- **Database changes** require an Alembic migration in the same change, tested on both an empty
  and a populated database (spec §7.3, §11.1).
- **Gateway/API/event changes** require the OpenAPI/event-schema artifacts to be regenerated and
  contract tests updated in the same change.
- **Policy behavior changes** require a policy-version bump plus a regression fixture run (see
  ADR-0003) — never a silent in-place rule edit.
- **New configuration** requires a matching update to `.env.example` and to
  `docs/appendix-a-configuration.md` (created in Phase 0).
- **Architecture deviations** from the mandatory stack, gateway topology, registry/domain model,
  policy-decision contract, execution-token model, organization isolation, event envelope,
  evidence conventions, repository top-level structure, deployment model, or safe-approval
  controls require a new ADR under `docs/adr/` **and explicit operator sign-off** before merging —
  this mirrors the launch guide's written-approval requirement, with the operator standing in for
  the coordinator/reviewer role.

## Hard rules (no exceptions)

- No secrets, provider API keys, private keys, or real sensitive prompts/data in source, tests,
  fixtures, or commit history — synthetic fixture data only.
- No hidden chain-of-thought capture from any model — only observable planning/tool-selection
  events may ever be recorded (spec §1.2, launch guide §1.2).
- High-risk/destructive tool actions stay fixture/sandbox-only until the approval, execution-token,
  and effect-verification controls for that action class are actually implemented and tested.
- A task is not "done" because code exists; it is done when its automated tests and acceptance
  evidence exist (see `PROJECT_PLAN.md` §1).

## Local quality gate

Run before closing any task:

```
pip install -r requirements-dev.txt -r backend/requirements.txt -r gateway/requirements.txt -r workers/requirements.txt
cd frontend && npm install && cd ..
./scripts/run_quality_checks.sh
```

This mirrors `.github/workflows/ci.yml` exactly, so a green local run means a green CI run.
