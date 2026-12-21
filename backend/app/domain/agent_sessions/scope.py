"""Effective-scope calculation (AG-T049) - the pure intersection function
behind AG-T050's "reject subsequent actions" enforcement.

ADR-0003 (Policy Engine Boundary) notes that a future execution-token
issuer (AG-T059) "is not part of" the policy engine and must instead
consult the authorization module built here. `calculate_effective_scope`
is the actual decision surface such an issuer (or any other caller) has to
go through: it folds together every independent constraint on what an
agent session may do right now, and is fail-closed by construction - see
the module-level warning below.
"""

from __future__ import annotations

from collections.abc import Iterable


def calculate_effective_scope(
    *,
    user_app_actions: frozenset[str] | None,
    agent_capabilities: frozenset[str] | None,
    task_scope_actions: frozenset[str] | None,
    tool_policy_actions: frozenset[str] | None,
    time_valid: bool,
) -> frozenset[str]:
    """Intersect every supplied action-set dimension into the set of
    actions actually permitted right now.

    Each of the four dimensions independently constrains what a session
    may do:

    - `user_app_actions`: what the human/app on whose behalf the agent is
      acting is themselves permitted to do.
    - `agent_capabilities`: what the registered agent (AG-T014) is capable
      of / permitted to attempt at all.
    - `task_scope_actions`: what the session's active delegation grants
      (AG-T048) currently permit, for this specific task.
    - `tool_policy_actions`: what the tool/MCP policy layer (AG-T051+)
      currently allows for the tools this session would need.

    A dimension passed as `None` means "this caller did not supply a
    constraint for this dimension" and is skipped when folding the
    intersection - it does *not* mean "unrestricted"; the caller is simply
    trusting the *other* supplied dimensions to constrain the result.
    `time_valid=False` is a hard gate applied before any intersection: an
    expired or not-yet-valid window immediately yields no permitted
    actions at all, because a token's time bound is not a set of actions
    to intersect against, it's a precondition for consulting scope at all.

    Fail-closed by design: if every dimension is `None` (the caller
    supplied zero real constraints) this function returns `frozenset()`,
    never "everything is allowed." There is deliberately no code path in
    this function that produces an unrestricted result - the only way to
    get a non-empty scope out of it is to actually supply at least one
    real constraint.
    """
    if not time_valid:
        return frozenset()

    dimensions: tuple[frozenset[str] | None, ...] = (
        user_app_actions,
        agent_capabilities,
        task_scope_actions,
        tool_policy_actions,
    )
    supplied: list[frozenset[str]] = [
        dimension for dimension in dimensions if dimension is not None
    ]

    if not supplied:
        return frozenset()

    effective = supplied[0]
    for dimension in supplied[1:]:
        effective &= dimension
    return effective


def actions_within_scope(actions: Iterable[str], effective_scope: frozenset[str]) -> bool:
    """`True` only if every one of `actions` is a member of
    `effective_scope` - the single predicate `authorize_action` uses to
    decide whether a requested action is currently permitted."""
    return all(action in effective_scope for action in actions)


__all__ = ["actions_within_scope", "calculate_effective_scope"]
