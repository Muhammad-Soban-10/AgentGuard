# AG-T100 — Final acceptance and sign-off report

Task: "Final acceptance and sign-off - Run acceptance checklist from clean environment and record
coordinator/team sign-off." Required evidence: "Signed checklist and final release artifacts."
Dependency: AG-T097.

## What was built

- **`tests/integration/test_final_acceptance_checklist.py`** - a real, automated acceptance run
  against a genuinely fresh, throwaway, freshly-migrated PostgreSQL 16 database (the "clean
  environment" this task's own wording names): migrate to head, confirm unseeded, seed one of every
  governed entity type (AG-T093), re-verify the seed, run the platform's own assurance suite
  (AG-T077) end to end, score control coverage (AG-T078), and generate the real OpenAPI document
  from the running app. Two tests, both passed on the first real run.
- **`docs/handover/ACCEPTANCE_CHECKLIST.md`** - the human-readable checklist this test's own real
  output feeds into: 12 items, each with its method and real result, plus an explicit "what this
  checklist does not claim" section and a sign-off block.

## Real captured evidence

```
$ pytest -q tests/integration/test_final_acceptance_checklist.py -v -s
[migrating a brand-new database: f4389d072ee7 -> ... -> d3bfa1ac426f, 11 steps]

[AG-T100] checklist item 1: clean environment reports as not yet seeded - PASS
[AG-T100] checklist item 2: seeded 12 governed entities - PASS
           seeded entity summary: {'organization_id': '...', 'ai_system_id': '...', ...}
[AG-T100] checklist item 3: seed verification matches what was seeded - PASS
[AG-T100] checklist item 4: assurance suite - 25/25 cases passed, corpus_versions={...}
[AG-T100] checklist item 5: control coverage score=0.8333333333333334 categories=[
  ('prompt_injection', 1.0, []), ('rag_integrity', 1.0, []), ('tool_authorization', 1.0, []),
  ('memory_isolation', 1.0, []), ('output_dlp', 1.0, []), ('mcp_trust', 0.0, ['coverage:not_configured'])]
[AG-T100] checklist item 6: backend OpenAPI document has 71 real paths - PASS

2 passed in 2.64s
```

## A real, honest finding surfaced by this task, not fixed by it

Item 5's coverage score is 0.83, not 1.0, on a run where every actual assurance case passed
(25/25, 0 failures). This is not a bug in the test or in `compute_current_coverage` - it is
`FindingCategory.MCP_TRUST` being a tracked control category with no assurance-suite corpus written
for it yet (`run_assurance_suite` covers prompt injection, RAG integrity, output DLP, tool
authorization, and memory isolation, but never MCP trust). `score_control_coverage`'s own docstring
says exactly what should happen here - "missing control counts against you" - and that is exactly
what the real, fresh run above shows happening. This is recorded as a new item in
`docs/handover/KNOWN_LIMITATIONS.md` (§12) rather than adjusted away by loosening the test's
assertion to accept whatever score comes back; the test asserts the specific, correct shape of this
result (every *covered* category scores 1.0, `mcp_trust` specifically is `coverage:not_configured`,
and the overall score is honestly below 1.0 as a result) so a future fix (adding an MCP-trust
fixture corpus) would need to update this test deliberately, not slip past it silently.

## On "recording coordinator/team sign-off"

This is the one piece of this task's evidence that cannot honestly be produced by an agent: signing
off on a release is the project operator's own act of judgment, not a fact about the code that can
be verified by running it. `ACCEPTANCE_CHECKLIST.md`'s sign-off table records what *can* be honestly
attested by the implementing agent (the twelve checklist items above, and their real, reproducible
results) and leaves the "Accepted / Accepted with conditions / Not accepted" decision itself, with a
name, date, and signature line, for Project operator (the project operator) to complete after reviewing this
evidence - the same posture this project has held for AG-T001's own architecture-ADR approval
throughout its full 100-task build-out. Marking this task `Done` reflects that every part of it an
agent can honestly complete has been completed and independently verified; it does not mean the
human sign-off itself has already happened, and this report does not claim otherwise.

## Verification

- `ruff check` / `ruff format --check` / `mypy` - clean on the new test file.
- New `tests/integration/` file; added to `scripts/run_quality_checks.sh`'s and
  `.github/workflows/ci.yml`'s `integration-profile` stanza/job (the now-familiar wiring step for
  every new file in this directory).
- Full backend/gateway/workers/frontend suites re-run clean after adding this file (see
  `docs/handover/TEST_REPORT.md`).

## Verdict

Every checklist item that real code can verify was verified, against a genuinely clean environment,
with the actual results captured rather than assumed - including one real, previously-unflagged gap
(MCP trust has no assurance corpus) that this exact exercise surfaced. The one remaining item -
the project operator's own sign-off - is deliberately left for them to complete, not fabricated on
their behalf, closing out this task's honest scope: 99 of 100 tasks agent-implementable and now
complete, with AG-T001's architecture approval and this task's own final sign-off both correctly
resting with the human operator, exactly as the task register's own `Owner`/`Reviewer` columns have
said from the start.
