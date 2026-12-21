"""Canonical gateway request envelope (AG-T023).

ADR-0002's gateway request flow is: authenticate client (AG-T024) -> assign
correlation/session/action IDs -> validate against the canonical gateway
envelope (this module) -> call backend domain services for a policy decision
-> return decision/execution token -> asynchronously persist the full event.

`GatewayEnvelope` is the wire shape every prompt/context/tool-call/
tool-result/output event is validated against before any of the rest of
that flow runs. It is deliberately narrow and strict:

- `extra="forbid"` - an unrecognized field is a client bug or a malformed/
  tampered request, not something to silently ignore.
- `correlation_id`/`session_id`/`action_id` are constrained to a safe id
  charset (`_ID_PATTERN`). These three values get embedded verbatim into
  structured JSON log lines, HTTP response headers and OpenTelemetry span
  attributes (see `app/core/observability.py`) - without this constraint a
  malicious value (a newline, a control character, an oversized string)
  could forge extra log lines or blow past size limits before any
  downstream code gets a chance to defend itself.
- `occurred_at` must be timezone-aware - a naive datetime is ambiguous
  about which timezone it was recorded in, which matters once events are
  correlated across services and persisted durably.
- `payload` is left as a generic bounded mapping here; AG-T026 layers
  per-`event_type` schemas and payload size limits on top of this envelope
  rather than baking them in here, so the envelope itself stays a stable
  contract as new event types are added.

`GATEWAY_EVENT_TYPES`/`GatewayEventType` are the single source of truth for
which event types the gateway accepts - reused by AG-T026's per-type payload
schemas and AG-T030's agent-span normalization so the set can't drift.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

GatewayEventType = Literal["prompt", "context", "tool_call", "tool_result", "output"]
GATEWAY_EVENT_TYPES: tuple[GatewayEventType, ...] = get_args(GatewayEventType)

# Safe for verbatim embedding in JSON log lines, HTTP headers and span
# attributes: no whitespace/control characters, no delimiters that could be
# mistaken for header/log-line structure.
_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")

# Generous but finite - a single envelope is one event, not a batch; the
# per-event-type schemas in AG-T026 apply tighter, field-specific bounds on
# top of this ceiling.
_MAX_PAYLOAD_KEYS = 64


def _validate_id_field(value: str, field_name: str) -> str:
    if not _ID_PATTERN.fullmatch(value):
        raise ValueError(
            f"{field_name} must be 1-128 characters from [A-Za-z0-9_.:-], got {value!r}"
        )
    return value


class GatewayEnvelope(BaseModel):
    """The canonical shape of one gateway-observed event."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    organization_id: uuid.UUID
    correlation_id: str = Field(min_length=1, max_length=128)
    session_id: str = Field(min_length=1, max_length=128)
    action_id: str = Field(min_length=1, max_length=128)
    event_type: GatewayEventType
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    payload: dict[str, Any] = Field(default_factory=dict, max_length=_MAX_PAYLOAD_KEYS)

    @field_validator("correlation_id")
    @classmethod
    def _correlation_id_is_safe(cls, value: str) -> str:
        return _validate_id_field(value, "correlation_id")

    @field_validator("session_id")
    @classmethod
    def _session_id_is_safe(cls, value: str) -> str:
        return _validate_id_field(value, "session_id")

    @field_validator("action_id")
    @classmethod
    def _action_id_is_safe(cls, value: str) -> str:
        return _validate_id_field(value, "action_id")

    @field_validator("occurred_at")
    @classmethod
    def _occurred_at_must_be_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("occurred_at must be timezone-aware, got a naive datetime")
        return value


__all__ = [
    "GATEWAY_EVENT_TYPES",
    "GatewayEnvelope",
    "GatewayEventType",
]
