"""AG-T059 evidence (domain layer): `is_token_usable`'s two independent
hard gates (never-consumed, not-yet-expired) and the naive/aware datetime
normalization it shares in shape with `agent_sessions.revocation`'s own
predicate. No dedicated domain-level test file existed for this module
before - it was previously only exercised indirectly through
`tool_authorization_service` tests, none of which pass a naive datetime,
leaving `_ensure_utc`'s naive-input branch uncovered (AG-T083)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.tool_authorization.token_validation import is_token_usable


def _aware(offset_seconds: float) -> datetime:
    return datetime.now(UTC) + timedelta(seconds=offset_seconds)


def test_an_unconsumed_unexpired_token_is_usable() -> None:
    assert (
        is_token_usable(
            consumed_at=None,
            expires_at=_aware(60),
            now=_aware(0),
        )
        is True
    )


def test_a_consumed_token_is_never_usable_even_if_unexpired() -> None:
    assert (
        is_token_usable(
            consumed_at=_aware(-1),
            expires_at=_aware(60),
            now=_aware(0),
        )
        is False
    )


def test_an_unconsumed_but_expired_token_is_not_usable() -> None:
    assert (
        is_token_usable(
            consumed_at=None,
            expires_at=_aware(-60),
            now=_aware(0),
        )
        is False
    )


def test_a_naive_now_is_treated_as_already_utc_not_an_error() -> None:
    """SQLite does not preserve tzinfo across a round-trip, so a naive
    value read back from it must be treated as UTC, never rejected -
    mirrors `agent_sessions.revocation`'s own documented behavior."""
    naive_now = datetime.now(UTC).replace(tzinfo=None)

    assert (
        is_token_usable(
            consumed_at=None,
            expires_at=_aware(60),
            now=naive_now,
        )
        is True
    )


def test_a_naive_expires_at_in_the_past_is_still_treated_as_expired() -> None:
    naive_expiry = (datetime.now(UTC) - timedelta(seconds=1)).replace(tzinfo=None)

    assert (
        is_token_usable(
            consumed_at=None,
            expires_at=naive_expiry,
            now=_aware(0),
        )
        is False
    )
