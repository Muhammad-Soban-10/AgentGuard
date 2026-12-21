"""Notifications/ticketing entities (AG-T082; spec "Integrate notifications
and ticketing fixture").

Two entities:

- `NotificationDeliveryRecord` - one outbound notification attempt series
  (an alert or approval notification), its channel, and its delivery
  lifecycle (`app.domain.notifications.enums.NotificationDeliveryStatus`).
  `reference_type`/`reference_id` name the entity it was raised for (an
  `ApprovalRequest` or a `Finding`) as a bare UUID, not a real FK - the
  standing no-cross-table-FK convention every other module already
  follows.
- `TicketLink` - an optional external case-tracker reference against one
  `Incident`, created via the same adapter-interface pattern
  (`TicketingAdapter`) as notification delivery.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.db import Base
from app.core.identifiers import IdentifierError
from app.core.models import CommonEntityMixin
from app.domain.notifications.enums import NotificationDeliveryStatus


def _utcnow() -> datetime:
    return datetime.now(UTC)


class NotificationDeliveryRecord(CommonEntityMixin, Base):
    """One outbound notification's delivery attempt history (AG-T082)."""

    __tablename__ = "notification_delivery_records"

    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    reference_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    reference_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(String(2000), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=NotificationDeliveryStatus.PENDING.value
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    last_error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @validates("status")
    def _validate_status(self, _key: str, value: str) -> str:
        try:
            NotificationDeliveryStatus(value)
        except ValueError as exc:
            allowed = ", ".join(member.value for member in NotificationDeliveryStatus)
            raise IdentifierError(f"status {value!r} must be one of: {allowed}") from exc
        return value


class TicketLink(CommonEntityMixin, Base):
    """One external ticketing-system reference against an `Incident`
    (AG-T082) - "optional external case link" per the task's own
    wording."""

    __tablename__ = "ticket_links"

    incident_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    ticket_system: Mapped[str] = mapped_column(String(64), nullable=False)
    external_ticket_id: Mapped[str] = mapped_column(String(128), nullable=False)
    external_url: Mapped[str] = mapped_column(String(500), nullable=False)


__all__ = ["NotificationDeliveryRecord", "TicketLink"]
