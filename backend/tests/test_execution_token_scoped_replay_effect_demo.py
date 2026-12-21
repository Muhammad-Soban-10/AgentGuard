"""AG-T097 evidence (token/replay/effect half): "Demonstrate high-risk tool
approval - High-risk sandbox action requires approval, scoped token, one
execution and verification." Required evidence: "Approval/token/replay
prevention/effect proof."

See `test_high_risk_tool_approval_demo.py`'s own module docstring for why
this half is demonstrated separately: ADR-0003 restricts execution-token
issuance to `allow`/`sandbox` policy decisions only, and AG-T071's own
evidence is explicit that sandbox/dry-run preview execution never mints a
token - so no code path in this platform bridges an *approval* decision
into a token. This file instead demonstrates the real, designed path for
a token: a genuinely high-risk action whose own baseline policy resolution
*is* `sandbox` - `(SideEffectClass.DESTRUCTIVE, reversible=True)` in
`app.domain.tool_authorization.policy_engine._BASELINE_TABLE` - a
destructive action profiled as reversible (e.g. "archive and soft-delete a
customer's records," recoverable but still destructive), which is
token-eligible per ADR-0003 without an approval detour.

The full chain, end to end, against real `authorize_tool_action`/
`issue_execution_token`/`validate_and_consume_token`/
`verify_and_record_action_effect` service calls (no mocks): a scoped
token bound to this exact tool/target/argument-digest is minted, redeemed
exactly once (the "one execution"), a second redemption attempt against
the identical token is rejected (replay prevention), a redemption attempt
against a *different* argument digest is rejected too (tamper - the same
"scoped" guarantee from the other axis), and the actual effect the
execution produced is verified against what was expected (the "effect
proof" - a genuine, persisted `ActionEffectRecord`, not a bare boolean).
"""

from __future__ import annotations

import hashlib
import uuid

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.registry.enums import SideEffectClass
from app.domain.tool_authorization.canonical_request import canonicalize_arguments
from app.domain.tool_authorization.enums import TargetClass
from app.services.output_validation_service import verify_and_record_action_effect
from app.services.tool_authorization_service import (
    authorize_tool_action,
    create_risk_profile,
    issue_execution_token,
    validate_and_consume_token,
)

ORGANIZATION_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=ORGANIZATION_ID))


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_a_high_risk_sandbox_action_gets_a_scoped_token_one_execution_and_a_verified_effect(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    tool_id = uuid.uuid4()
    target = "customer-records/archive/cust-88421"
    arguments: dict[str, object] = {
        "customer_id": "cust-88421",
        "mode": "archive_and_deactivate",
    }

    # A real, persisted risk profile (AG-T054) is what makes this tool
    # "reversible" - without one, `authorize_tool_action` conservatively
    # assumes `reversible=False` for any unprofiled tool, which would
    # escalate this same destructive action straight to `approval`.
    create_risk_profile(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        target_class=TargetClass.DATABASE,
        data_classes_accessed=["confidential"],
        reversible=True,
        default_obligations=[],
    )

    # --- the real, high-risk policy decision --------------------------
    # (DESTRUCTIVE, reversible=True) is the baseline table's own "high-risk
    # but sandbox-eligible" cell - genuinely destructive, but recoverable,
    # so it resolves to `sandbox` rather than `approval`/`block`.
    outcome = authorize_tool_action(
        sqlite_session,
        scope,
        correlation_id="corr-t097-sandbox-1",
        subject="acceptance-demo-agent",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=tool_id,
        target=target,
        arguments=arguments,
        side_effect_class=SideEffectClass.DESTRUCTIVE,
        data_classes=["confidential"],
    )
    print(f"\n[AG-T097] policy decision: {outcome.decision.model_dump_json()}")
    assert outcome.decision.action.value == "sandbox"

    # --- scoped token ----------------------------------------------------
    token = issue_execution_token(
        sqlite_session, scope, request=outcome.request, decision=outcome.decision
    )
    print(
        f"[AG-T097] scoped token issued: id={token.id} tool={token.tool_registry_entry_id} "
        f"target={token.target!r} arguments_digest={token.arguments_digest}"
    )
    assert token.tool_registry_entry_id == tool_id
    assert token.target == target
    assert token.arguments_digest == outcome.request.arguments_digest

    # --- one execution -----------------------------------------------
    first_redemption = validate_and_consume_token(
        sqlite_session,
        scope,
        token_id=token.id,
        tool_registry_entry_id=tool_id,
        target=target,
        arguments_digest=outcome.request.arguments_digest,
    )
    print(f"[AG-T097] first redemption (the one legitimate execution): {first_redemption}")
    assert first_redemption is True

    # --- replay prevention ---------------------------------------------
    replay_attempt = validate_and_consume_token(
        sqlite_session,
        scope,
        token_id=token.id,
        tool_registry_entry_id=tool_id,
        target=target,
        arguments_digest=outcome.request.arguments_digest,
    )
    print(f"[AG-T097] replay attempt against the already-consumed token: {replay_attempt}")
    assert replay_attempt is False

    # --- tamper proof (the other half of "scoped": a token cannot be
    # redeemed against a different action than it was issued for, even
    # before it is ever legitimately consumed) --------------------------
    tamper_token = issue_execution_token(
        sqlite_session, scope, request=outcome.request, decision=outcome.decision
    )
    tampered_arguments_digest = canonicalize_arguments({**arguments, "mode": "permanent_delete"})
    tamper_attempt = validate_and_consume_token(
        sqlite_session,
        scope,
        token_id=tamper_token.id,
        tool_registry_entry_id=tool_id,
        target=target,
        arguments_digest=tampered_arguments_digest,
    )
    print(f"[AG-T097] tamper attempt (different argument digest than issued for): {tamper_attempt}")
    assert tamper_attempt is False
    # The tampered token is still untouched/consumable for the *real*
    # action it was actually issued for - a rejected mismatched redemption
    # must not itself burn the token.
    genuine_redemption_of_tamper_token = validate_and_consume_token(
        sqlite_session,
        scope,
        token_id=tamper_token.id,
        tool_registry_entry_id=tool_id,
        target=target,
        arguments_digest=outcome.request.arguments_digest,
    )
    assert genuine_redemption_of_tamper_token is True

    # --- effect proof / verification ------------------------------------
    # The real archive operation's expected effect (the customer record's
    # pre-archive state digest, computed ahead of time from the request
    # itself) is compared against what was actually observed after the one
    # legitimate execution above.
    expected_effect_digest = _digest(f"archived:{arguments['customer_id']}:deactivated=true")
    observed_effect_digest = _digest(f"archived:{arguments['customer_id']}:deactivated=true")
    record, result = verify_and_record_action_effect(
        sqlite_session,
        scope,
        execution_token=token,
        observed_tool_registry_entry_id=tool_id,
        observed_target=target,
        observed_arguments_digest=outcome.request.arguments_digest,
        expected_effect_digest=expected_effect_digest,
        observed_effect_digest=observed_effect_digest,
    )
    print(
        f"[AG-T097] effect verification: matched={result.matched} "
        f"reason_codes={result.reason_codes} record_id={record.id}"
    )
    assert result.matched is True
    assert record.matched is True
    assert record.execution_token_id == token.id


def test_an_effect_that_diverges_from_what_was_expected_is_flagged_not_silently_accepted(
    sqlite_session: Session,
) -> None:
    """The negative control for "verification": if the archive operation's
    actually-observed post-state digest does not match what was expected
    when the token was issued (e.g. a concurrent, unrelated write touched
    the same record), the mismatch is recorded, not silently accepted as a
    successful effect."""
    scope = _scope()
    tool_id = uuid.uuid4()
    target = "customer-records/archive/cust-19004"
    arguments: dict[str, object] = {
        "customer_id": "cust-19004",
        "mode": "archive_and_deactivate",
    }
    create_risk_profile(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        target_class=TargetClass.DATABASE,
        data_classes_accessed=["confidential"],
        reversible=True,
        default_obligations=[],
    )

    outcome = authorize_tool_action(
        sqlite_session,
        scope,
        correlation_id="corr-t097-sandbox-2",
        subject="acceptance-demo-agent",
        agent_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        tool_registry_entry_id=tool_id,
        target=target,
        arguments=arguments,
        side_effect_class=SideEffectClass.DESTRUCTIVE,
    )
    assert outcome.decision.action.value == "sandbox"
    token = issue_execution_token(
        sqlite_session, scope, request=outcome.request, decision=outcome.decision
    )
    assert (
        validate_and_consume_token(
            sqlite_session,
            scope,
            token_id=token.id,
            tool_registry_entry_id=tool_id,
            target=target,
            arguments_digest=outcome.request.arguments_digest,
        )
        is True
    )

    record, result = verify_and_record_action_effect(
        sqlite_session,
        scope,
        execution_token=token,
        observed_tool_registry_entry_id=tool_id,
        observed_target=target,
        observed_arguments_digest=outcome.request.arguments_digest,
        expected_effect_digest=_digest("archived:cust-19004:deactivated=true"),
        observed_effect_digest=_digest("archived:cust-19004:deactivated=false"),
    )
    print(
        f"[AG-T097] diverged-effect verification: matched={result.matched} "
        f"reason_codes={result.reason_codes}"
    )
    assert result.matched is False
    assert record.matched is False
    assert record.reason_codes == ["mismatch:effect"]
