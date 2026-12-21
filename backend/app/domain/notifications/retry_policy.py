"""Pure retry/backoff/dead-letter policy for notification delivery
(AG-T082). No I/O, no adapter awareness - `notification_service` is the
only caller, deciding what to do next with a delivery attempt's outcome.
"""

from __future__ import annotations

_BASE_DELAY_SECONDS = 30
_MAX_DELAY_SECONDS = 3600


def next_retry_delay_seconds(attempt_count: int) -> int:
    """Exponential backoff: 30s, 60s, 120s, 240s, ... capped at 1 hour.
    `attempt_count` is the number of attempts made so far (1 after the
    first failed attempt), so the delay before attempt `attempt_count + 1`
    is `30 * 2 ** (attempt_count - 1)`."""
    if attempt_count < 1:
        raise ValueError("attempt_count must be at least 1")
    delay = _BASE_DELAY_SECONDS * (2 ** (attempt_count - 1))
    return min(delay, _MAX_DELAY_SECONDS)


def should_dead_letter(attempt_count: int, max_attempts: int) -> bool:
    """`True` once `attempt_count` (attempts made so far, all failed) has
    reached `max_attempts` - no further retry will be scheduled, and the
    delivery is terminal until a human/operator intervenes."""
    return attempt_count >= max_attempts


__all__ = ["next_retry_delay_seconds", "should_dead_letter"]
