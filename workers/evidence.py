"""Evidence record construction (AG-T025).

An "evidence record" is the durable representation of one gateway-observed
event once a worker has finished processing it - a stand-in for what
AG-T032's transactional outbox will eventually persist for real. Keeping
construction in one place guarantees every evidence record, however it was
produced, carries the same identifying fields (organization/correlation/
session/action ids, plus the OpenTelemetry trace id) needed to correlate it
back to the request that produced it - this is the last of the four legs
("gateway, API, worker and evidence") AG-T025 propagates request/session/
action IDs across.

AG-T030 reuses `build_evidence_record` for normalized agent-span/planning
events, passing only allowlisted `observed_fields` - see that module for why
hidden reasoning/chain-of-thought content must never end up here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class EvidenceRecord:
    organization_id: str
    correlation_id: str
    session_id: str
    action_id: str
    trace_id: str
    event_type: str
    observed_fields: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "organization_id": self.organization_id,
            "correlation_id": self.correlation_id,
            "session_id": self.session_id,
            "action_id": self.action_id,
            "trace_id": self.trace_id,
            "event_type": self.event_type,
            "observed_fields": dict(self.observed_fields),
        }


def build_evidence_record(
    *,
    organization_id: str,
    correlation_id: str,
    session_id: str,
    action_id: str,
    trace_id: str,
    event_type: str,
    observed_fields: dict[str, Any] | None = None,
) -> EvidenceRecord:
    return EvidenceRecord(
        organization_id=organization_id,
        correlation_id=correlation_id,
        session_id=session_id,
        action_id=action_id,
        trace_id=trace_id,
        event_type=event_type,
        observed_fields=dict(observed_fields or {}),
    )


__all__ = ["EvidenceRecord", "build_evidence_record"]
