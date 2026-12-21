"""Per-event-type payload schemas and bounded limits (AG-T026).

`GatewayEnvelope` (AG-T023) validates the envelope's own fields but leaves
`payload` as a generic bounded mapping - a deliberate layering choice so the
envelope's contract doesn't have to change every time a new event type or
payload field is added. This module is that next layer: one Pydantic model
per `GatewayEventType`, each with field-specific bounds appropriate to what
that event actually carries (a prompt's text is not the same shape, or the
same reasonable size, as a tool call's arguments), plus
`validate_event_payload` to dispatch `envelope.payload` to the right one.

Every bound here exists to stop a single malicious or buggy caller from
using one gateway request to allocate unbounded memory, blow past log/
storage budgets, or smuggle an oversized blob past casual review - not to
model a complete, permanently-fixed product schema. `MAX_TOOL_ARGUMENT_KEYS`
etc. can grow later; they should never simply be removed.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.envelope import GatewayEventType

# Text fields: generous enough for real prompts/outputs/RAG context, bounded
# so a single event can't carry an arbitrarily large string.
_MAX_PROMPT_TEXT_LENGTH = 16_000
_MAX_CONTEXT_CONTENT_LENGTH = 32_000
_MAX_OUTPUT_TEXT_LENGTH = 16_000
_MAX_TOOL_RESULT_LENGTH = 32_000

_MAX_TOOL_NAME_LENGTH = 200
_MAX_SOURCE_LENGTH = 200
_MAX_TOOL_ARGUMENT_KEYS = 32


class PromptPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=_MAX_PROMPT_TEXT_LENGTH)


class ContextPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1, max_length=_MAX_SOURCE_LENGTH)
    content: str = Field(min_length=1, max_length=_MAX_CONTEXT_CONTENT_LENGTH)


class ToolCallPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(min_length=1, max_length=_MAX_TOOL_NAME_LENGTH)
    arguments: dict[str, Any] = Field(default_factory=dict, max_length=_MAX_TOOL_ARGUMENT_KEYS)


class ToolResultPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(min_length=1, max_length=_MAX_TOOL_NAME_LENGTH)
    status: Literal["success", "error"]
    result: str = Field(default="", max_length=_MAX_TOOL_RESULT_LENGTH)


class OutputPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=_MAX_OUTPUT_TEXT_LENGTH)


EVENT_PAYLOAD_MODELS: dict[GatewayEventType, type[BaseModel]] = {
    "prompt": PromptPayload,
    "context": ContextPayload,
    "tool_call": ToolCallPayload,
    "tool_result": ToolResultPayload,
    "output": OutputPayload,
}


def validate_event_payload(event_type: GatewayEventType, payload: dict[str, Any]) -> BaseModel:
    """Parse `payload` against the schema registered for `event_type`.

    Raises `pydantic.ValidationError` on any mismatch (missing/extra
    field, a value over its bound, wrong type, ...) - callers let it
    propagate to FastAPI's exception handler (a 422) the same way a
    request-body model would.
    """
    model = EVENT_PAYLOAD_MODELS[event_type]
    return model.model_validate(payload)


__all__ = [
    "EVENT_PAYLOAD_MODELS",
    "ContextPayload",
    "OutputPayload",
    "PromptPayload",
    "ToolCallPayload",
    "ToolResultPayload",
    "validate_event_payload",
]
