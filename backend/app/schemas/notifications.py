"""Notifications/ticketing API schemas (AG-T082; ADR-0001's
`app/schemas/`).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class NotificationDeliveryRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    event_type: str
    reference_type: str
    reference_id: uuid.UUID
    channel: str
    subject: str
    body: str
    status: str
    attempt_count: int
    max_attempts: int
    last_error: str | None
    next_attempt_at: datetime | None
    delivered_at: datetime | None


class TicketLinkCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticket_system: str = Field(default="fixture-tracker", min_length=1, max_length=64)
    summary: str = Field(min_length=1, max_length=2000)


class TicketLinkRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    incident_id: uuid.UUID
    ticket_system: str
    external_ticket_id: str
    external_url: str


__all__ = [
    "NotificationDeliveryRecordRead",
    "TicketLinkCreateRequest",
    "TicketLinkRead",
]
