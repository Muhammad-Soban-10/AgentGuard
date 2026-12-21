# ADR-0003: Policy Engine Boundary

Status: Accepted

## Context

Multiple modules produce policy-style decisions: prompt/instruction defense (allow/annotate/
transform/quarantine/block), RAG retrieval authorization, tool authorization (allow/block/redact/
modify/sandbox/require-approval), and output DLP (release/redact/quarantine/block). The spec
requires every decision to carry reason codes, a policy/rule version, evidence references and
correlation ID (spec §4.9–4.10, execution package §8), and requires policy content to never be
hard-coded into UI components (execution package §2.2).

## Decision

- A single shared policy-evaluation kernel lives in `backend/app/policies/engine.py`: given a
  versioned rule set + a canonical decision-request object, it returns a canonical
  `PolicyDecision` (decision, reason codes, obligations, policy_version, evidence_refs,
  confidence). Each domain module (prompt defense, tool authorization, output DLP) supplies its
  own rule set and request shape but calls the same kernel — this is the shared base referenced in
  ADR-0001's consequences and in `PROJECT_PLAN.md` §6.
- Rule sets are versioned data (YAML/JSON under `backend/app/policies/<module>/rules/`), loaded and
  validated at startup; a rule-set change requires a version bump and a regression fixture run
  (execution package §7.4, launch guide §8), never a silent in-place edit.
- The classifier interface (AG-T038) is a pluggable, timeout-bounded, confidence-scored
  component that the deterministic rules call optionally — deterministic rules always run first
  and always produce a fallback decision if the classifier is unavailable, so the module never
  silently fails open because a classifier timed out.
- Execution tokens (AG-T059) are issued only by the authorization module after a policy decision
  of `allow`/`sandbox`, and are action+target+argument-digest-bound — the token issuer is not part
  of the policy kernel itself, it consumes the kernel's decision.

## Consequences

- Building the kernel once in Phase 0/1 instead of once per module (as flagged in
  `PROJECT_PLAN.md`) is the single biggest scope-reduction available for solo work, and keeps
  decision explainability consistent across all eleven modules for free.
- Any policy behavior change anywhere in the system now has one required checklist: version bump +
  regression fixture, satisfying the launch guide's git/change-control rule uniformly.

## Gateway / policy / event compatibility impact

Establishes the policy-decision contract required by spec §4.9–4.11; does not alter it.

## Rollback

If a specific module's decision shape turns out to need fields the shared kernel can't express,
that module can define a superset schema that embeds the canonical `PolicyDecision` fields plus
extensions — the kernel contract itself does not need to change.
