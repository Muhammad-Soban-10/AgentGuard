"""Dual-control, timeout and cancellation policy (AG-T072; spec module 10,
ADR-0001).

Two small, pure, versioned policy pieces:

- `determine_required_approvals` - a policy-driven approval threshold from
  a decision's own reason codes, the same "reason codes drive a downstream
  policy" shape `output_validation.destination_policy.evaluate_
  destination_policy` (AG-T068) already established for a different
  decision. Dual control triggers on the *conjunction* of
  `risk:side_effect:destructive` and `risk:irreversible` - an irreversible
  destructive action specifically - rather than on `risk:irreversible`
  alone: `evaluate_tool_policy` (AG-T057) appends `risk:irreversible`
  unconditionally to *every* unprofiled tool's decision (AG-T054's
  conservative default is always non-reversible), so gating on that code
  alone would make dual control the default for nearly every
  approval-eligible request rather than the deliberately narrow "this
  specific action cannot be undone" case it is meant for.
- `is_approval_expired` - a pure time predicate mirroring
  `tool_authorization.token_validation.is_token_usable`'s shape exactly
  (AG-T059): given a fixed `expires_at` and the caller's own `now`, answer
  one question, nothing else.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

DUAL_CONTROL_POLICY_VERSION = "1"


def _ensure_utc(value: datetime) -> datetime:
    """Normalize to a timezone-aware UTC datetime - the same SQLite-
    round-trip guard `tool_authorization.token_validation._ensure_utc`
    (AG-T059) already established: SQLite does not preserve tzinfo across
    a `DateTime(timezone=True)` round-trip, so a naive value read back
    from it is always treated as already being UTC, never as an error."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


# An irreversible *destructive* action requires a second, independent
# approver - one approver rubber-stamping a two-person-rule action would
# defeat the point of dual control. Both codes must be present; each one
# individually is too common (see the module docstring) to be a reliable
# dual-control signal on its own.
_DUAL_CONTROL_REASON_CODES: frozenset[str] = frozenset(
    {"risk:side_effect:destructive", "risk:irreversible"}
)

DEFAULT_APPROVAL_TTL = timedelta(hours=24)


def determine_required_approvals(reason_codes: list[str]) -> int:
    """How many distinct approvers must approve before an `ApprovalRequest`
    transitions to `APPROVED` (AG-T072). A matching reason-code
    combination can only raise the requirement above the default of one,
    never lower it - the same escalation-only direction
    `memory_security.contamination.evaluate_memory_write_contamination`
    (AG-T063) and `tool_authorization.policy_engine.evaluate_tool_policy`
    (AG-T057) already established, applied here to a threshold rather
    than to an action."""
    if _DUAL_CONTROL_REASON_CODES.issubset(reason_codes):
        return 2
    return 1


def is_approval_expired(*, expires_at: datetime, now: datetime) -> bool:
    """Whether an `ApprovalRequest` has passed its timeout (AG-T072). A
    request is usable strictly before its expiry instant and expired from
    that instant onward - the same strict-less-than boundary
    `is_token_usable` (AG-T059) uses (there, `now < expires_at` means
    usable; here it is inverted to mean expired at/after that instant)."""
    return not (_ensure_utc(now) < _ensure_utc(expires_at))


__all__ = [
    "DEFAULT_APPROVAL_TTL",
    "DUAL_CONTROL_POLICY_VERSION",
    "determine_required_approvals",
    "is_approval_expired",
]
