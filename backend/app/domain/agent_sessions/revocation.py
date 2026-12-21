"""Pure usability predicates for sessions and grants (AG-T047-T050).

Deliberately pure, no-DB functions - the same "decision logic never
touches a session" architecture `app.domain.prompt_defense` established
for prompt/RAG defense (AG-T035-T039): these predicates take already-loaded
values and `now`, and return a plain `bool`. `app.services.
agent_sessions_service.authorize_action` is the one place that combines a
fresh DB read with these predicates - keeping the predicates themselves
free of I/O is what makes them exhaustively unit-testable (AG-T049's
scope-calculation matrix, AG-T050's revocation tests) without a database at
all.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.domain.agent_sessions.enums import GrantStatus, SessionStatus


def _ensure_utc(value: datetime) -> datetime:
    """Normalize to a timezone-aware UTC datetime.

    Every datetime this module ever compares was written via each
    model's own `_utcnow()` helper - always UTC. Real Postgres round-trips
    a `DateTime(timezone=True)` column back as timezone-aware, but SQLite
    (used by this test suite and the migration harness, per AG-T008's
    dialect-portability approach) does not preserve tzinfo across a
    round-trip: the same column comes back naive. A naive value here is
    therefore always treated as already being UTC, never as an error -
    this keeps these predicates correct against both backends without the
    caller having to know which one it's talking to.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def is_session_usable(status: str, expires_at: datetime, now: datetime) -> bool:
    """A session is usable only while it is still `active` *and* has not
    yet expired. Both conditions are hard gates - an active-but-expired
    session is not usable, and neither is a revoked-but-not-yet-expired
    one; AG-T050's revocation must take effect immediately, it cannot wait
    for `expires_at`."""
    if status != SessionStatus.ACTIVE.value:
        return False
    return _ensure_utc(now) < _ensure_utc(expires_at)


def is_grant_usable(
    status: str, valid_from: datetime, valid_until: datetime, now: datetime
) -> bool:
    """A grant is usable only while it is `active` *and* `now` falls within
    its `[valid_from, valid_until)` validity window."""
    if status != GrantStatus.ACTIVE.value:
        return False
    return _ensure_utc(valid_from) <= _ensure_utc(now) < _ensure_utc(valid_until)


__all__ = ["is_grant_usable", "is_session_usable"]
