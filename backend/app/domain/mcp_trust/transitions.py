"""MCP server trust lifecycle - the state machine (AG-T051; spec module 6
"MCP Trust/Tool Registry", ADR-0001).

`McpServerRegistryEntry.trust_state` (AG-T017) already persists one of
`app.domain.registry.enums.TrustState`'s five values, and
`app.services.registry_service.update_mcp_server_registry_entry` already
records every change to it via `RegistryChangeEvent` (AG-T017's own
"revocation... tracked by the same shared audit-trail mechanism" evidence).
What AG-T017 did *not* add - and this module does - is a notion of which
transitions are actually *legal*: today any trust_state can jump to any
other trust_state with no gate at all.

This task's own evidence names a four-word lifecycle - approved, degraded,
quarantined, revoked - that does not literally match `TrustState`'s five
members. Rather than fork a second, parallel trust vocabulary (which would
mean two independent "is this MCP server trusted" answers depending on
which enum a caller reads, and would break AG-T017's already-shipped
`PATCH /mcp-servers/{id}` contract, its Pydantic schema, and its tests),
this module treats the task's four words as *aliases* for four of
`TrustState`'s existing five members, and adds the fifth (`UNTRUSTED`) as
the state a newly-registered server starts in before its first approval:

    untrusted   (starting point; not yet approved)
    approved    -> TrustState.TRUSTED
    degraded    -> TrustState.RESTRICTED
    quarantined -> TrustState.PROVISIONAL
    revoked     -> TrustState.REVOKED   (terminal - see ALLOWED_TRANSITIONS)

`app.services.mcp_trust_service.transition_mcp_server_trust` is the one
call site that goes through `validate_transition` before ever calling
`update_mcp_server_registry_entry` - so illegal jumps (e.g. out of
`REVOKED`, or `UNTRUSTED` straight to `RESTRICTED` without ever having
been approved) are rejected before they reach the audit trail, not
silently recorded as if they were legitimate.
"""

from __future__ import annotations

from app.domain.registry.enums import TrustState

# A transition to the same state is always a no-op and always legal -
# checked separately in `validate_transition` rather than duplicated into
# every row below.
ALLOWED_TRANSITIONS: dict[TrustState, frozenset[TrustState]] = {
    TrustState.UNTRUSTED: frozenset({TrustState.TRUSTED, TrustState.REVOKED}),
    TrustState.TRUSTED: frozenset(
        {TrustState.RESTRICTED, TrustState.PROVISIONAL, TrustState.REVOKED}
    ),
    TrustState.RESTRICTED: frozenset(
        {TrustState.TRUSTED, TrustState.PROVISIONAL, TrustState.REVOKED}
    ),
    TrustState.PROVISIONAL: frozenset(
        {TrustState.TRUSTED, TrustState.RESTRICTED, TrustState.REVOKED}
    ),
    # Terminal: AG-T050's "revocation must take effect immediately and
    # stay in effect" philosophy applies here too - once revoked, an MCP
    # server can never be transitioned back into any trusted state.
    TrustState.REVOKED: frozenset(),
}


class IllegalTrustTransition(ValueError):
    """Raised when a requested trust-state transition is not in
    `ALLOWED_TRANSITIONS` (and is not a same-state no-op)."""


def is_transition_allowed(current: TrustState, target: TrustState) -> bool:
    """`True` if moving from `current` to `target` is legal - always `True`
    for a same-state no-op, otherwise looked up in `ALLOWED_TRANSITIONS`."""
    if current == target:
        return True
    return target in ALLOWED_TRANSITIONS[current]


def validate_transition(current: TrustState, target: TrustState) -> None:
    """Raise `IllegalTrustTransition` if `current -> target` is not legal;
    otherwise return normally. The one gate `transition_mcp_server_trust`
    must always call before persisting a trust-state change."""
    if not is_transition_allowed(current, target):
        raise IllegalTrustTransition(
            f"cannot transition MCP server trust state from {current.value!r} to {target.value!r}"
        )


__all__ = [
    "ALLOWED_TRANSITIONS",
    "IllegalTrustTransition",
    "is_transition_allowed",
    "validate_transition",
]
