"""Tool authorization policy evaluation engine (AG-T057).

Mirrors `app.domain.prompt_defense.conflict_resolution`'s shape almost
exactly, for a different module: a small, explicit, versioned precedence
table (`_BASELINE_TABLE`) keyed by a tool's own risk metadata
(`side_effect_class`, `reversible` - AG-T018/AG-T054) decides a *baseline*
decision, and the request's classification (AG-T056: sensitive values,
external destinations, impact keywords) can only ever escalate that
baseline to something *more* restrictive, never relax it - the same
escalation-only philosophy `conflict_resolution.py`'s classifier
escalation already established, reused here so "a confident signal can
only make things more careful" is one consistent rule across both
modules, not a coincidence.

`PolicyDecision.reason_codes` here are machine codes only
(`app.domain.tool_authorization.reason_codes.humanize_reason_codes` turns
them into sentences, AG-T058); obligations are resolved separately too
(`app.domain.tool_authorization.obligations.resolve_obligations`) so this
module stays focused on exactly one question: what action does this
request's risk profile and classification result in.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.domain.registry.enums import SideEffectClass
from app.domain.tool_authorization.classification import TargetClassification
from app.domain.tool_authorization.enums import PolicyAction

POLICY_ENGINE_VERSION = "1"

_ACTION_RANK: dict[PolicyAction, int] = {
    PolicyAction.ALLOW: 0,
    PolicyAction.MODIFY: 1,
    PolicyAction.SANDBOX: 2,
    PolicyAction.APPROVAL: 3,
    PolicyAction.BLOCK: 4,
}

# The versioned baseline table: (side_effect_class, reversible) -> action,
# before any classification-driven escalation. A read-only tool is always
# safe regardless of reversibility; every other side-effect class treats
# "not reversible" as strictly more serious than "reversible."
_BASELINE_TABLE: dict[tuple[SideEffectClass, bool], PolicyAction] = {
    (SideEffectClass.READ_ONLY, True): PolicyAction.ALLOW,
    (SideEffectClass.READ_ONLY, False): PolicyAction.ALLOW,
    (SideEffectClass.WRITE, True): PolicyAction.ALLOW,
    (SideEffectClass.WRITE, False): PolicyAction.MODIFY,
    (SideEffectClass.DESTRUCTIVE, True): PolicyAction.SANDBOX,
    (SideEffectClass.DESTRUCTIVE, False): PolicyAction.APPROVAL,
    (SideEffectClass.EXTERNAL_EFFECT, True): PolicyAction.APPROVAL,
    (SideEffectClass.EXTERNAL_EFFECT, False): PolicyAction.BLOCK,
}


class PolicyDecision(BaseModel):
    """One tool-authorization policy decision (AG-T057): the action, the
    policy version it was decided under, and the machine reason codes
    that justify it."""

    model_config = ConfigDict(extra="forbid")

    action: PolicyAction
    policy_version: str
    reason_codes: list[str] = Field(default_factory=list, max_length=20)


def _escalate(action: PolicyAction, candidate: PolicyAction) -> PolicyAction:
    if _ACTION_RANK[candidate] > _ACTION_RANK[action]:
        return candidate
    return action


def evaluate_tool_policy(
    *,
    side_effect_class: SideEffectClass,
    reversible: bool,
    classification: TargetClassification,
) -> PolicyDecision:
    """Decide allow/modify/block/approval/sandbox for one tool call
    (AG-T057), from its own risk metadata and the classification of its
    target/arguments."""
    action = _BASELINE_TABLE[(side_effect_class, reversible)]
    reason_codes = [f"risk:side_effect:{side_effect_class.value}"]
    if not reversible:
        reason_codes.append("risk:irreversible")

    if classification.contains_sensitive_value:
        reason_codes.append("classification:sensitive_value")
        action = _escalate(action, PolicyAction.MODIFY)

    for keyword in classification.impact_indicators:
        reason_codes.append(f"classification:impact_indicator:{keyword}")
    if classification.impact_indicators:
        action = _escalate(action, PolicyAction.APPROVAL)

    if classification.external_destination:
        reason_codes.append("classification:external_destination")
        action = _escalate(action, PolicyAction.APPROVAL)

    return PolicyDecision(
        action=action,
        policy_version=POLICY_ENGINE_VERSION,
        reason_codes=reason_codes,
    )


__all__ = ["POLICY_ENGINE_VERSION", "PolicyDecision", "evaluate_tool_policy"]
