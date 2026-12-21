"""Fail-open/fail-closed action classes (AG-T033).

ADR-0002 is explicit that fail-open/fail-closed behavior "is an explicit
versioned decision table keyed by action class - never a single global
flag." This module is that table. It answers exactly one question: when the
thing that would normally produce a real security decision (the policy
engine of ADR-0003, still a placeholder per `app/domain/hooks.py`; an
upstream model call that times out; an MCP server that becomes unreachable)
is *unavailable*, what should happen to a request of a given action class -
let it through (fail open) or deny it (fail closed)?

Four action classes, ordered least to most consequential:

- `read_only` - cannot change any state (a search, a lookup).
- `low_risk` - a state change with limited/reversible blast radius (writing
  a scratch note, updating a draft).
- `high_risk` - a state change with real, harder-to-reverse consequences
  (sending an email, modifying a production record).
- `destructive` - an irreversible or maximally consequential action
  (deleting data, transferring funds).

The decision table is versioned (`ACTION_CLASS_DECISION_TABLE_VERSION`)
because it is a security-relevant configuration, not incidental code - a
future change to it must be a deliberate, reviewed, traceable event (a
version bump plus a regression run against fixed cases), never a silent
in-place edit, mirroring how ADR-0003 requires policy rule-set changes to
work.
"""

from __future__ import annotations

from typing import Literal

from app.core.config import Settings
from app.domain.hooks import Decision, HookResult

ActionClass = Literal["read_only", "low_risk", "high_risk", "destructive"]
FailureMode = Literal["fail_open", "fail_closed"]

ACTION_CLASSES: tuple[ActionClass, ...] = ("read_only", "low_risk", "high_risk", "destructive")

# Bump this whenever the table below changes, and re-run the fixed
# regression cases in `gateway/tests/test_action_classes.py` (AG-T033
# evidence: "Decision matrix tests") against the new version.
ACTION_CLASS_DECISION_TABLE_VERSION = "1"

# The versioned decision table itself. `read_only`/`low_risk` fail open
# (availability wins when nothing can go materially wrong from letting the
# request through); `high_risk`/`destructive` fail closed (never let a
# consequential, hard-to-reverse action through un-evaluated) - this mirrors
# `Settings.fail_closed_high_risk`'s existing intent (AG-T004) but, per
# ADR-0002, generalizes it to all four classes explicitly instead of one
# boolean covering only "high risk."
_DECISION_TABLE: dict[ActionClass, FailureMode] = {
    "read_only": "fail_open",
    "low_risk": "fail_open",
    "high_risk": "fail_closed",
    "destructive": "fail_closed",
}


def resolve_failure_mode(action_class: ActionClass) -> FailureMode:
    """The table lookup itself - the one place `_DECISION_TABLE` is read,
    so every caller sees the same versioned decision."""
    return _DECISION_TABLE[action_class]


def classify_action(*, side_effect_class: str, risk_default: str) -> ActionClass:
    """Map a tool's registered `side_effect_class`/`risk_default` (AG-T018's
    `ToolRegistryEntry` vocabulary - passed as plain strings here rather
    than importing the backend's registry enums, since the gateway is a
    separate deployable per ADR-0002 and must not take a hard dependency on
    another service's internal types) onto one of this module's four action
    classes.

    `side_effect_class == "destructive"` always wins outright regardless of
    `risk_default` - an action that is destructive by nature must never be
    downgraded by an optimistic risk rating. Otherwise, `risk_default`
    decides between `high_risk` (high/critical), `low_risk` (medium), and
    `read_only` only for a genuinely read-only side effect; any other
    non-destructive side effect with a low risk rating is still treated as
    `low_risk`, never `read_only`, since "no side effect" is the only thing
    `read_only` means here.
    """
    if side_effect_class == "destructive":
        return "destructive"
    if risk_default in ("high", "critical"):
        return "high_risk"
    if side_effect_class == "read_only":
        return "read_only"
    return "low_risk"


def handle_policy_engine_failure(
    action_class: ActionClass, *, settings: Settings, reason: str
) -> HookResult:
    """The `HookResult` to return when a real security decision could not
    be obtained (policy engine down, upstream timeout, ...) for a request
    of the given `action_class`. Fails open (`ALLOW`) or closed (`BLOCK`)
    strictly per `_DECISION_TABLE` - `settings` is accepted (and its
    `fail_closed_high_risk`/`high_risk_actions_enabled` flags are honored as
    an *additional* restriction) but can only ever make a fail-open class
    stricter, never make a fail-closed class more permissive; the table is
    always the floor.
    """
    failure_mode = resolve_failure_mode(action_class)

    # `Settings._high_risk_actions_require_fail_closed` (AG-T004) already
    # guarantees `high_risk_actions_enabled=True implies fail_closed_high_risk
    # =True`; here we additionally honor an operator turning high-risk
    # actions off entirely, which must never be weaker than the table.
    if action_class in ("high_risk", "destructive") and not settings.high_risk_actions_enabled:
        failure_mode = "fail_closed"

    decision: Decision = "ALLOW" if failure_mode == "fail_open" else "BLOCK"
    return HookResult(
        hook_name="action_class_failure_mode",
        decision=decision,
        reason=(
            f"policy unavailable ({reason}); action_class={action_class} "
            f"resolved to {failure_mode} per decision table v"
            f"{ACTION_CLASS_DECISION_TABLE_VERSION}"
        ),
    )


__all__ = [
    "ACTION_CLASSES",
    "ACTION_CLASS_DECISION_TABLE_VERSION",
    "ActionClass",
    "FailureMode",
    "classify_action",
    "handle_policy_engine_failure",
    "resolve_failure_mode",
]
