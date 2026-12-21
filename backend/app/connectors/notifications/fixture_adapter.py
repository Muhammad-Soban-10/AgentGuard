"""Fixture notification/ticketing adapters (AG-T082; ADR-0001: connectors
live only under `backend/app/connectors/<provider>/` and return canonical
domain models).

These are the "notifications and ticketing fixture" the task names - real,
deterministic, testable implementations of `app.domain.notifications.
adapter.NotificationAdapter`/`TicketingAdapter`, not stubs that always
succeed. `FixtureNotificationAdapter` can be configured to simulate a
transient failure for the first N attempts against a given reference id,
which is what makes the retry/backoff/dead-letter path in
`notification_service` deterministically testable without any real network
flakiness - the same "known gap, real and testable, not silently papered
over" posture the rest of this batch's fixture-backed modules already
take (`investigation_service.run_assurance_suite`'s fixture corpora,
AG-T077).
"""

from __future__ import annotations

import hashlib
import uuid

from app.domain.notifications.adapter import (
    NotificationEvent,
    NotificationSendResult,
    TicketCreateRequest,
    TicketCreateResult,
)

_FIXTURE_TICKET_SYSTEM_HOST = "https://fixture-tracker.local/tickets"


class FixtureNotificationAdapter:
    """A deterministic notification adapter. `fail_first_n_attempts` maps a
    `reference_id` to how many of its `send()` calls should report a
    simulated transient failure before succeeding (0 or omitted means
    "always succeed") - set per-instance so a caller (a test, or an admin
    exercising the retry endpoint against a known-flaky reference) can
    reproduce a specific failure/retry sequence exactly."""

    def __init__(self, *, fail_first_n_attempts: dict[uuid.UUID, int] | None = None) -> None:
        self._fail_first_n_attempts = dict(fail_first_n_attempts or {})
        self._attempts_seen: dict[uuid.UUID, int] = {}
        self.sent: list[NotificationEvent] = []

    def send(self, event: NotificationEvent) -> NotificationSendResult:
        seen = self._attempts_seen.get(event.reference_id, 0) + 1
        self._attempts_seen[event.reference_id] = seen
        threshold = self._fail_first_n_attempts.get(event.reference_id, 0)
        if seen <= threshold:
            return NotificationSendResult(
                delivered=False,
                error=f"simulated transient failure on attempt {seen} of {threshold}",
            )
        self.sent.append(event)
        return NotificationSendResult(delivered=True)


class FixtureTicketingAdapter:
    """A deterministic ticketing adapter: derives a stable fixture ticket
    id from `incident_id` (so creating a ticket for the same incident twice
    is idempotent-looking, even though `notification_service.link_
    external_ticket` itself only ever calls this once per incident) rather
    than a random one, so tests never need to special-case a random id."""

    def create_ticket(self, request: TicketCreateRequest) -> TicketCreateResult:
        digest = hashlib.sha256(request.incident_id.bytes).hexdigest()[:10].upper()
        ticket_id = f"FIX-{digest}"
        return TicketCreateResult(
            external_ticket_id=ticket_id,
            external_url=f"{_FIXTURE_TICKET_SYSTEM_HOST}/{ticket_id}",
        )


__all__ = ["FixtureNotificationAdapter", "FixtureTicketingAdapter"]
