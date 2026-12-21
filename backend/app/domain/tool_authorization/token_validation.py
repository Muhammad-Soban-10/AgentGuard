"""Execution token usability predicate (AG-T059).

A pure, no-DB predicate mirroring `app.domain.agent_sessions.revocation.
is_session_usable`'s shape - "not consumed and not expired" is the same
kind of hard-gate-on-two-independent-conditions check `is_session_usable`
already made for sessions, now made for tokens. Kept as its own small
module rather than imported from `agent_sessions` because ADR-0001
accepts this exact duplication risk across modules deliberately (each
module's service/domain boilerplate is expected to be independently
readable) rather than introduce a cross-module dependency for four lines
of logic.
"""

from __future__ import annotations

from datetime import UTC, datetime


def _ensure_utc(value: datetime) -> datetime:
    """Normalize to a timezone-aware UTC datetime - see
    `app.domain.agent_sessions.revocation._ensure_utc`'s docstring for why
    this is necessary: SQLite does not preserve tzinfo across a
    `DateTime(timezone=True)` round-trip the way Postgres does, so a
    naive value read back from SQLite is always treated as already being
    UTC, never as an error."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def is_token_usable(consumed_at: datetime | None, expires_at: datetime, now: datetime) -> bool:
    """A token is usable only if it has never been consumed *and* has not
    yet expired. Both are hard gates - an unexpired-but-already-consumed
    token is not usable (replay protection), and neither is an
    unconsumed-but-expired one."""
    if consumed_at is not None:
        return False
    return _ensure_utc(now) < _ensure_utc(expires_at)


__all__ = ["is_token_usable"]
