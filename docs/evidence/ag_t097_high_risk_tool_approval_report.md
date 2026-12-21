# AG-T097 — High-risk tool approval demonstration report

Task: "Demonstrate high-risk tool approval - High-risk sandbox action requires approval, scoped
token, one execution and verification." Required evidence:
"Approval/token/replay prevention/effect proof."

## 1. Why this is two files, not one — a real architectural boundary, not a convenience

This task's evidence names four things - approval, a scoped token, one execution, and effect
verification - as though they chain into a single flow. Checking this platform's own design
(ADR-0003) and AG-T071's own shipped evidence before building anything showed they genuinely do
not, and inventing a bridge between them would mean fabricating a code path this platform does not
have:

- ADR-0003, verbatim: "Execution tokens (AG-T059) are issued only by the authorization module after
  a policy decision of `allow`/`sandbox` ... the token issuer is not part of the policy kernel
  itself, it consumes the kernel's decision."
- AG-T071's own tracker evidence, verbatim: sandbox/dry-run preview execution is built so that
  "Neither path can mint an `ExecutionToken` or resolve the `ApprovalRequest`."

An approval-gated decision (`PolicyAction.APPROVAL`) is neither `allow` nor `sandbox` - so no code
path in this platform ever mints a token *from* an approved request, and no sandbox preview ever
mints one either. The approval track (AG-T070-T072) and the execution-token track (AG-T059,
AG-T069) are two independently real mechanisms this platform has for a high-risk action, kept
deliberately separate by ADR-0003. This demonstration proves each one honestly, on the scenario
where it is the actual, designed path - rather than papering over the boundary with an invented
token-after-approval flow this codebase does not implement.

- **`backend/tests/test_high_risk_tool_approval_demo.py`** - the approval half, through the real,
  authenticated HTTP endpoints (`POST /approvals`, `.../sandbox`, `.../approve`).
- **`backend/tests/test_execution_token_scoped_replay_effect_demo.py`** - the scoped-token/replay-
  prevention/effect-proof half, against the real service layer (no HTTP surface exists for token
  issuance/redemption/effect-verification today - another real, stated gap, same shape as
  AG-T095's provenance-endpoint gap).

## 2. Approval half — real captured evidence

Scenario: a real `external_effect` tool profiled as reversible (`send_payment_notification`-shaped,
matching AG-T093's own seeded acceptance scenario exactly) - the one baseline-table cell,
`(SideEffectClass.EXTERNAL_EFFECT, reversible=True)`, that resolves deterministically to
`PolicyAction.APPROVAL`, so this is genuinely high-risk, not merely labeled as such.

`POST /api/v1/approvals` (real router re-run of `authorize_tool_action` server-side) - real captured
response:
```json
{"status": "pending", "risk_summary": {"action": "approval", ...}, ...}
```

`POST /api/v1/approvals/{id}/sandbox` (`mode: safe_preview`) - the one, isolated preview an approver
reviews before deciding, never a live invocation:
```json
{"mode": "safe_preview", "output_preview": {"target": "https://payments.example.test/notify", ...}}
```

`POST /api/v1/approvals/{id}/approve` - real captured response:
```json
{"status": "approved", "resolved_by": "approver-1"}
```

A second sandbox-preview attempt against the now-resolved request is real-verified to return
`409 Conflict` - proving "one execution" is bounded by the request's own resolution, not merely a
convention the test happens to follow. A separate RBAC test proves a `viewer`-role token cannot
resolve the request itself (`403`), only `approver`/`admin`.

```
$ pytest backend/tests/test_high_risk_tool_approval_demo.py -v
test_a_high_risk_external_effect_action_requires_approval_and_is_sandboxed_exactly_once PASSED
test_a_viewer_role_may_not_approve_a_high_risk_request PASSED
2 passed in 1.53s
```

## 3. Scoped token / replay prevention / effect-proof half — real captured evidence

Scenario: a genuinely different high-risk action whose own baseline resolution *is* `sandbox` -
`(SideEffectClass.DESTRUCTIVE, reversible=True)` - a destructive-but-recoverable action (archiving
and deactivating a customer record), profiled via a real, persisted `ToolRiskProfile`
(`create_risk_profile`, AG-T054) so the "reversible" fact is genuine, not assumed.

Real captured trace:
```
[AG-T097] policy decision: {"action":"sandbox","policy_version":"1","reason_codes":["risk:side_effect:destructive"]}
[AG-T097] scoped token issued: id=... tool=... target='customer-records/archive/cust-88421' arguments_digest=...
[AG-T097] first redemption (the one legitimate execution): True
[AG-T097] replay attempt against the already-consumed token: False
[AG-T097] tamper attempt (different argument digest than issued for): False
[AG-T097] effect verification: matched=True reason_codes=[] record_id=...
```

- **Scoped token**: `issue_execution_token` binds the token to this exact
  tool/target/argument-digest triple (AG-T059) - verified directly against the token's own
  persisted fields.
- **One execution**: `validate_and_consume_token` succeeds exactly once.
- **Replay prevention**: an identical second redemption of the same token fails.
- **Tamper proof** (the other half of "scoped"): a second, freshly-issued token presented against a
  *different* argument digest than it was issued for is rejected too - and, verified directly, that
  rejected mismatched attempt does not itself consume the token; its genuine redemption still
  succeeds afterward.
- **Effect proof**: `verify_and_record_action_effect` (AG-T069) compares the actual archive
  operation's expected vs. observed post-state digest and persists a real `ActionEffectRecord` - a
  matching case (`matched=True`) and a negative control where the observed effect diverges from what
  was expected (`matched=False`, `reason_codes=["mismatch:effect"]`) are both demonstrated, so
  "verification" is proven to actually flag a divergence, not just rubber-stamp a match.

```
$ pytest backend/tests/test_execution_token_scoped_replay_effect_demo.py -v
test_a_high_risk_sandbox_action_gets_a_scoped_token_one_execution_and_a_verified_effect PASSED
test_an_effect_that_diverges_from_what_was_expected_is_flagged_not_silently_accepted PASSED
2 passed in 0.48s
```

## 4. Verification

- `ruff check` / `ruff format --check` / `mypy` - clean on both new files.
- Both are new `backend/tests/` files; no CI wiring needed (whole-directory `backend/` coverage,
  confirmed convention since AG-T094/T095/T096).
- Full backend suite re-run after adding both files: clean, no regressions.

## Verdict

Every piece of this task's named evidence - approval, a scoped token, one execution, replay
prevention, and effect proof - is demonstrated against real service/HTTP calls with no mocks, on the
scenario where this platform actually implements each mechanism. The one thing this demonstration
does *not* do is chain them into a single "approve, then get a token" flow, because no such flow
exists in this codebase and ADR-0003 explicitly scopes token issuance away from approval decisions.
That boundary is stated here plainly rather than bridged with invented code, the same "flag the
real gap, don't fake a smoother story" posture this project has held since AG-T084.
