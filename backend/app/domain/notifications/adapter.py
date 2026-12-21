"""Canonical notification/ticketing adapter contract (AG-T082; ADR-0001:
"Provider/SDK-specific code ... lives only in `backend/app/connectors/
<provider>/` and must return canonical domain models - connectors never
leak SDK types into `domain/` or `services/`").

This module defines the contract every adapter must satisfy - two small
`Protocol`s plus the plain pydantic value objects they exchange - so the
domain/service layer only ever depends on this contract, never on a
specific provider's SDK types. `app.connectors.notifications.fixture_
adapter` is the one concrete implementation this batch ships; a future
real provider (email, Slack, PagerDuty, Jira, ...) would live in its own
`app/connectors/notifications/<provider>_adapter.py` implementing the same
two protocols, and `notification_service` would not need to change at
all - it only ever calls `.send(...)`/`.create_ticket(...)`.
"""

from __future__ import annotations

import uuid
from typing import Protocol

from pydantic import BaseModel, ConfigDict


class NotificationEvent(BaseModel):
    """One outbound notification, built by `notification_service` from a
    referenced entity (an `ApprovalRequest` or a `Finding`) - the canonical
    shape every adapter's `send` receives, regardless of channel."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_type: str
    subject: str
    body: str
    reference_type: str
    reference_id: uuid.UUID


class NotificationSendResult(BaseModel):
    """What an adapter's `send` reports back: whether it delivered, and if
    not, a human-readable reason `notification_service` records as `last_
    error` and uses to decide the next retry delay."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    delivered: bool
    error: str | None = None


class NotificationAdapter(Protocol):
    def send(self, event: NotificationEvent) -> NotificationSendResult: ...


class TicketCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    incident_id: uuid.UUID
    summary: str


class TicketCreateResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    external_ticket_id: str
    external_url: str


class TicketingAdapter(Protocol):
    def create_ticket(self, request: TicketCreateRequest) -> TicketCreateResult: ...


__all__ = [
    "NotificationAdapter",
    "NotificationEvent",
    "NotificationSendResult",
    "TicketCreateRequest",
    "TicketCreateResult",
    "TicketingAdapter",
]
