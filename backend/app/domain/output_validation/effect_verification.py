"""Action-effect verifier (AG-T069).

Compares what an `ExecutionToken` (AG-T059) was actually issued for -
which tool, which target, which argument digest - against the action that
is now claiming to redeem it, plus the *effect* the approval was granted
on the understanding it would have (`expected_effect_digest`, a digest of
whatever "expected result/source state" means for that action - the
caller computes it, this module only compares) against what was actually
observed (`observed_effect_digest`). A pure, no-DB comparison function -
the same shape `app.domain.tool_authorization.token_validation` already
uses for the token's own expiry/replay checks - so it is exhaustively
unit-testable without a database; `app.services.output_validation_service.
verify_and_record_action_effect` is the one place that combines this with
persistence, for the same "predicates stay pure, one service function
does the I/O" reason `app.domain.agent_sessions.revocation`'s module
docstring documents."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, Field

EFFECT_VERIFICATION_VERSION = "1"


class EffectVerificationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verification_version: str
    matched: bool
    reason_codes: list[str] = Field(default_factory=list, max_length=20)


def verify_action_effect(
    *,
    token_tool_registry_entry_id: uuid.UUID,
    token_target: str,
    token_arguments_digest: str,
    observed_tool_registry_entry_id: uuid.UUID,
    observed_target: str,
    observed_arguments_digest: str,
    expected_effect_digest: str,
    observed_effect_digest: str,
) -> EffectVerificationResult:
    reason_codes: list[str] = []
    if token_tool_registry_entry_id != observed_tool_registry_entry_id:
        reason_codes.append("mismatch:tool")
    if token_target != observed_target:
        reason_codes.append("mismatch:target")
    if token_arguments_digest != observed_arguments_digest:
        reason_codes.append("mismatch:arguments_digest")
    if expected_effect_digest != observed_effect_digest:
        reason_codes.append("mismatch:effect")
    return EffectVerificationResult(
        verification_version=EFFECT_VERIFICATION_VERSION,
        matched=not reason_codes,
        reason_codes=reason_codes,
    )


__all__ = ["EFFECT_VERIFICATION_VERSION", "EffectVerificationResult", "verify_action_effect"]
