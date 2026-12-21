"""The canonical published-event contract (spec §5.7).

The specification fixes the envelope every event AgentGuard publishes must
use:

```json
{
  "event_id": "uuid",
  "event_type": "agentguard.record.changed",
  "source_project": "agentguard",
  "organization_id": "uuid",
  "occurred_at": "RFC3339 UTC",
  "schema_version": 1,
  "subject": {"type": "entity", "id": "uuid"},
  "data": {"safe_summary": "..."},
  "correlation_id": "uuid"
}
```

`project-manifest.yaml` already declared `events_schema_version: 1`, but
nothing in the codebase produced this shape - the outbox published a raw
`GatewayEventRecord`, whose fields are AgentGuard's own internal ones. This
module is the translation layer: `build_published_event` turns an internal
record into the published contract, so a downstream consumer depends on the
documented envelope rather than on this service's table columns.

**`data` carries a safe summary, never a payload.** §4.10 and §8.5 both say
the same thing in different words: references, labels and hashes travel;
prompt/context content does not. `build_published_event` therefore never
copies a gateway event's `payload` into `data` - it derives a short,
structural description of it and a digest, which is what a consumer needs to
correlate and verify without receiving the sensitive content itself.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

#: The `source_project` every event from this platform carries, so a consumer
#: multiplexing several projects' events can route on one stable field.
SOURCE_PROJECT = "agentguard"

#: Matches `project-manifest.yaml`'s `contracts.events_schema_version`. Bump
#: both together; a consumer is entitled to branch on this value.
EVENT_SCHEMA_VERSION = 1

#: The one event type this release publishes. Kept as an explicit constant
#: (rather than an f-string at the call site) so every producer emits a
#: byte-identical type string.
EVENT_TYPE_RECORD_CHANGED = "agentguard.record.changed"


class EventSubject(BaseModel):
    """What the event is *about* - a type/id pair rather than a bare id, so
    a consumer never has to infer the entity kind from the event type."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: str
    id: str


class PublishedEvent(BaseModel):
    """One event in the §5.7 contract shape."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: uuid.UUID
    event_type: str = EVENT_TYPE_RECORD_CHANGED
    # Pinned as a `Literal`, not a plain `str`: `source_project` is what a
    # consumer multiplexing several projects' events routes on, so a typo in
    # a future producer must be a type error here rather than a silently
    # misrouted event.
    source_project: Literal["agentguard"] = "agentguard"
    organization_id: uuid.UUID
    occurred_at: datetime
    schema_version: int = EVENT_SCHEMA_VERSION
    subject: EventSubject
    data: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str

    def to_json(self) -> str:
        """Deterministic JSON for transport or hashing: sorted keys, RFC3339
        timestamps."""
        return json.dumps(self.model_dump(mode="json"), sort_keys=True)


def payload_digest(payload: dict[str, Any]) -> str:
    """SHA-256 over the payload's canonical JSON. Lets a consumer prove two
    events describe identical content without ever seeing that content."""
    canonical = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def build_safe_summary(event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Derive a publishable summary of an internal event payload.

    Structural facts only - which keys were present, how large the payload
    was, and its digest. Never a value from the payload itself, because a
    gateway event's payload is exactly where prompt and tool-argument
    content lives.
    """
    return {
        "safe_summary": f"{event_type} event recorded",
        "payload_keys": sorted(str(key) for key in payload),
        "payload_digest": payload_digest(payload),
    }


def build_published_event(
    *,
    organization_id: uuid.UUID,
    subject_type: str,
    subject_id: uuid.UUID | str,
    correlation_id: str,
    internal_event_type: str,
    payload: dict[str, Any],
    occurred_at: datetime | None = None,
    event_id: uuid.UUID | None = None,
) -> PublishedEvent:
    return PublishedEvent(
        event_id=event_id or uuid.uuid4(),
        organization_id=organization_id,
        occurred_at=occurred_at or datetime.now(UTC),
        subject=EventSubject(type=subject_type, id=str(subject_id)),
        data=build_safe_summary(internal_event_type, payload),
        correlation_id=correlation_id,
    )


__all__ = [
    "EVENT_SCHEMA_VERSION",
    "EVENT_TYPE_RECORD_CHANGED",
    "SOURCE_PROJECT",
    "EventSubject",
    "PublishedEvent",
    "build_published_event",
    "build_safe_summary",
    "payload_digest",
]
