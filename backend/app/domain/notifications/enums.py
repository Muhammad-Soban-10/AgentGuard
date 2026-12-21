"""Notifications/ticketing vocabulary (AG-T082)."""

from __future__ import annotations

from enum import StrEnum


class NotificationDeliveryStatus(StrEnum):
    """One `NotificationDeliveryRecord`'s lifecycle (AG-T082).

    `PENDING` -> `SENT` (success) or `FAILED` (a retryable failure, with
    `next_attempt_at` set) -> `DEAD_LETTER` (the same failure again after
    `max_attempts` is reached - terminal, no further retry). `FAILED` and
    `DEAD_LETTER` are the two failure states the task's own evidence
    requirement ("notification failure/retry tests") names; the difference
    between them is exactly whether a retry is still going to happen.
    """

    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"


__all__ = ["NotificationDeliveryStatus"]
