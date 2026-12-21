"""Agent Identity/Delegation/Session Manager enums (AG-T047-T050; spec
module 5, ADR-0001).

Two independent lifecycle enums, one per entity in `models.py`: a session's
`status` and a grant's `status`. They happen to share the same two values
today (`active`/`revoked`) but are kept as separate `StrEnum`s rather than
one shared enum, because a session and the grants delegated under it are
revoked independently (AG-T050: revoking a session must reject that
session's subsequent actions immediately; AG-T048 revokes one grant without
necessarily revoking the session it belongs to) - collapsing them into one
type would wrongly suggest their lifecycles are coupled.
"""

from __future__ import annotations

from enum import StrEnum


class SessionStatus(StrEnum):
    """An `AgentSession`'s lifecycle state (AG-T047, AG-T050)."""

    ACTIVE = "active"
    REVOKED = "revoked"


class GrantStatus(StrEnum):
    """A `DelegationGrant`'s lifecycle state (AG-T048)."""

    ACTIVE = "active"
    REVOKED = "revoked"


__all__ = ["GrantStatus", "SessionStatus"]
