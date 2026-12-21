"""AG-T082 evidence (domain layer): the pure retry/backoff/dead-letter
policy, and the fixture adapters' own deterministic failure-simulation
behavior - independent of the database or API layer.
"""

from __future__ import annotations

import uuid

import pytest

from app.connectors.notifications.fixture_adapter import (
    FixtureNotificationAdapter,
    FixtureTicketingAdapter,
)
from app.core.identifiers import IdentifierError
from app.domain.notifications.adapter import NotificationEvent, TicketCreateRequest
from app.domain.notifications.models import NotificationDeliveryRecord
from app.domain.notifications.retry_policy import next_retry_delay_seconds, should_dead_letter


def test_next_retry_delay_seconds_backs_off_exponentially() -> None:
    assert next_retry_delay_seconds(1) == 30
    assert next_retry_delay_seconds(2) == 60
    assert next_retry_delay_seconds(3) == 120
    assert next_retry_delay_seconds(4) == 240


def test_next_retry_delay_seconds_is_capped() -> None:
    assert next_retry_delay_seconds(20) == 3600


def test_next_retry_delay_seconds_rejects_a_non_positive_attempt_count() -> None:
    with pytest.raises(ValueError, match="attempt_count"):
        next_retry_delay_seconds(0)


@pytest.mark.parametrize(
    ("attempt_count", "max_attempts", "expected"),
    [(1, 3, False), (2, 3, False), (3, 3, True), (4, 3, True)],
)
def test_should_dead_letter(attempt_count: int, max_attempts: int, expected: bool) -> None:
    assert should_dead_letter(attempt_count, max_attempts) is expected


def _event(reference_id: uuid.UUID) -> NotificationEvent:
    return NotificationEvent(
        event_type="finding_opened",
        subject="subject",
        body="body",
        reference_type="finding",
        reference_id=reference_id,
    )


def test_fixture_notification_adapter_fails_the_configured_number_of_attempts_then_succeeds() -> (
    None
):
    reference_id = uuid.uuid4()
    adapter = FixtureNotificationAdapter(fail_first_n_attempts={reference_id: 2})

    first = adapter.send(_event(reference_id))
    second = adapter.send(_event(reference_id))
    third = adapter.send(_event(reference_id))

    assert first.delivered is False
    assert second.delivered is False
    assert third.delivered is True
    assert len(adapter.sent) == 1


def test_fixture_notification_adapter_defaults_to_always_succeeding() -> None:
    adapter = FixtureNotificationAdapter()

    result = adapter.send(_event(uuid.uuid4()))

    assert result.delivered is True
    assert result.error is None


def test_fixture_ticketing_adapter_is_deterministic_for_the_same_incident_id() -> None:
    adapter = FixtureTicketingAdapter()
    incident_id = uuid.uuid4()

    first = adapter.create_ticket(TicketCreateRequest(incident_id=incident_id, summary="s"))
    second = adapter.create_ticket(TicketCreateRequest(incident_id=incident_id, summary="s"))

    assert first == second
    assert first.external_ticket_id.startswith("FIX-")
    assert first.external_url.endswith(first.external_ticket_id)


def test_fixture_ticketing_adapter_differs_across_incidents() -> None:
    adapter = FixtureTicketingAdapter()

    a = adapter.create_ticket(TicketCreateRequest(incident_id=uuid.uuid4(), summary="s"))
    b = adapter.create_ticket(TicketCreateRequest(incident_id=uuid.uuid4(), summary="s"))

    assert a.external_ticket_id != b.external_ticket_id


def test_a_notification_delivery_record_with_an_unknown_status_raises_on_construction() -> None:
    """`NotificationDeliveryRecord.status` is validated at the model layer,
    the same defense-in-depth posture every other enum-backed status/tier/
    operation column in this batch already applies."""
    with pytest.raises(IdentifierError, match="status"):
        NotificationDeliveryRecord(
            event_type="finding_opened",
            reference_type="finding",
            reference_id=uuid.uuid4(),
            channel="fixture",
            subject="s",
            body="b",
            status="not-a-real-status",
            attempt_count=0,
            max_attempts=3,
        )
