"""Decision obligation resolution (AG-T058, second half): what must
*additionally happen* as a consequence of a policy decision - "machine
obligations such as redaction or approval" (this task's own wording).

Two sources are unioned: a baseline obligation implied by the decision's
own `PolicyAction` (e.g. every `approval` decision implies
`require_approval`, regardless of which tool it was), and the tool's own
`ToolRiskProfile.default_obligations` (AG-T054) - a baseline the tool
carries on every decision about it, such as a financial tool that always
notifies its owner even on an outright `allow`. The union is deduplicated
and returned in a fixed, deterministic order (`Obligation`'s own
declaration order) rather than whatever order the two sources happened to
list them in, so the same decision always reports the same obligation
list.
"""

from __future__ import annotations

from app.domain.tool_authorization.enums import Obligation, PolicyAction

_BASELINE_OBLIGATIONS: dict[PolicyAction, frozenset[Obligation]] = {
    PolicyAction.ALLOW: frozenset(),
    PolicyAction.MODIFY: frozenset({Obligation.REDACT_OUTPUT}),
    PolicyAction.SANDBOX: frozenset({Obligation.SANDBOX_EXECUTION}),
    PolicyAction.APPROVAL: frozenset({Obligation.REQUIRE_APPROVAL}),
    PolicyAction.BLOCK: frozenset({Obligation.LOG_ONLY}),
}

_DECLARATION_ORDER: tuple[Obligation, ...] = tuple(Obligation)


def resolve_obligations(action: PolicyAction, default_obligations: list[str]) -> list[str]:
    """The final obligation list for one decision (AG-T058): the
    action's own baseline obligations, unioned with the tool's
    `default_obligations`, deduplicated, in `Obligation`'s declaration
    order. An unrecognized entry in `default_obligations` (not a real
    `Obligation` member) is dropped rather than raised - a risk profile
    is operator-authored data, and a typo there must not crash
    authorization for every request against that tool."""
    combined: set[Obligation] = set(_BASELINE_OBLIGATIONS[action])
    for raw in default_obligations:
        try:
            combined.add(Obligation(raw))
        except ValueError:
            continue
    return [obligation.value for obligation in _DECLARATION_ORDER if obligation in combined]


__all__ = ["resolve_obligations"]
