"""Ingest agent spans and observable planning events (AG-T030).

An agentic upstream (a framework doing multi-step tool-use/planning) can
emit far more than a user-visible action: some agent frameworks expose an
internal scratchpad, chain-of-thought, or "thinking" trace alongside the
plan/tool-selection steps a human reviewer is actually meant to see. This
module's whole job is to make sure only the latter ever reaches an
OpenTelemetry span - "Trace contains observable actions only" (the AG-T030
evidence requirement) is a security property, not an implementation detail:
a span attribute is exported, indexed and displayed by whatever backend
consumes traces, so anything hidden that leaks in here leaks everywhere
downstream of it too.

Two independent defenses, same shape as `app/security/redaction.py`'s
(AG-T029) - allowlist by default, denylist as defense in depth:

- `ObservableAction` is a **strict allowlist**: `normalize_agent_event`
  builds one from only the handful of fields it declares, so a raw event
  dict's arbitrary extra keys (named the "hidden" thing or not) simply
  never make it into the object at all - there is no field to carry them.
- `_HIDDEN_FIELD_NAMES` is a denylist purely for observability: if a raw
  event happened to include one of these well-known "internal reasoning"
  key names, `normalize_agent_event` notes that (by key name only, never
  by value) so an operator can see a caller is sending data the gateway is
  already dropping - not because the denylist is what keeps it out.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from opentelemetry.trace import Span, Tracer
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.envelope import GatewayEnvelope

logger = logging.getLogger("agentguard.gateway.agent_spans")

ActionType = Literal["plan_step", "tool_selection", "tool_call", "tool_result"]

_MAX_SUMMARY_LENGTH = 2_000
_MAX_TOOL_NAME_LENGTH = 200

# Field names a raw agent event might carry that must never end up in a
# span - noted (by name only) for operator visibility, never trusted as
# the only thing keeping them out (see module docstring).
_HIDDEN_FIELD_NAMES = frozenset(
    {
        "chain_of_thought",
        "hidden_reasoning",
        "scratchpad",
        "internal_thoughts",
        "reasoning",
        "thinking",
        "private_notes",
        "raw_model_output",
    }
)


class ObservableAction(BaseModel):
    """The only shape a normalized agent event can take - every field here
    is safe to attach to a span verbatim. There is deliberately no field
    for free-form internal reasoning of any kind."""

    model_config = ConfigDict(extra="forbid")

    action_type: ActionType
    summary: str = Field(min_length=1, max_length=_MAX_SUMMARY_LENGTH)
    tool_name: str | None = Field(default=None, max_length=_MAX_TOOL_NAME_LENGTH)


def normalize_agent_event(raw: dict[str, Any]) -> ObservableAction:
    """Build an `ObservableAction` from only the allowlisted fields of
    `raw`, silently ignoring everything else. Never raises for the
    *presence* of unexpected/hidden fields - it just never carries them
    forward - but still raises `pydantic.ValidationError` if the
    observable fields themselves are missing or malformed, the same as
    any other event schema in this codebase.
    """
    present_hidden_fields = _HIDDEN_FIELD_NAMES & raw.keys()
    if present_hidden_fields:
        logger.warning(
            "agent event carried hidden-reasoning field name(s), dropped before normalization",
            extra={"hidden_field_names": sorted(present_hidden_fields)},
        )

    allowed_keys = ObservableAction.model_fields.keys()
    filtered = {key: value for key, value in raw.items() if key in allowed_keys}
    return ObservableAction.model_validate(filtered)


def record_agent_span(tracer: Tracer, envelope: GatewayEnvelope, event: ObservableAction) -> Span:
    """Start (and immediately end) a span for one normalized agent event.
    Every attribute set here comes from `event` (allowlisted) or the
    envelope's own ids - nothing from any other source, so nothing hidden
    can reach this call site even by accident.
    """
    with tracer.start_as_current_span(f"agent.{event.action_type}") as span:
        span.set_attribute("correlation_id", envelope.correlation_id)
        span.set_attribute("session_id", envelope.session_id)
        span.set_attribute("action_id", envelope.action_id)
        span.set_attribute("agent.action_type", event.action_type)
        span.set_attribute("agent.summary", event.summary)
        if event.tool_name is not None:
            span.set_attribute("agent.tool_name", event.tool_name)
        return span


__all__ = [
    "ActionType",
    "ObservableAction",
    "normalize_agent_event",
    "record_agent_span",
]
