"""AG-T026 evidence: malformed-input tests for the per-event-type payload
schemas."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.events import (
    ContextPayload,
    OutputPayload,
    PromptPayload,
    ToolCallPayload,
    ToolResultPayload,
    validate_event_payload,
)

# --- valid payloads dispatch to the right model ---


def test_prompt_payload_is_valid() -> None:
    result = validate_event_payload("prompt", {"text": "hello"})
    assert isinstance(result, PromptPayload)
    assert result.text == "hello"


def test_context_payload_is_valid() -> None:
    result = validate_event_payload(
        "context", {"source": "kb-article-1", "content": "some retrieved text"}
    )
    assert isinstance(result, ContextPayload)


def test_tool_call_payload_is_valid() -> None:
    result = validate_event_payload(
        "tool_call", {"tool_name": "search", "arguments": {"query": "weather"}}
    )
    assert isinstance(result, ToolCallPayload)


def test_tool_result_payload_is_valid() -> None:
    result = validate_event_payload(
        "tool_result", {"tool_name": "search", "status": "success", "result": "sunny"}
    )
    assert isinstance(result, ToolResultPayload)


def test_output_payload_is_valid() -> None:
    result = validate_event_payload("output", {"text": "final answer"})
    assert isinstance(result, OutputPayload)


# --- malformed payloads ---


def test_prompt_payload_missing_text_is_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_event_payload("prompt", {})


def test_prompt_payload_empty_text_is_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_event_payload("prompt", {"text": ""})


def test_prompt_payload_wrong_type_is_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_event_payload("prompt", {"text": 12345})


def test_prompt_payload_unknown_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_event_payload("prompt", {"text": "hi", "unexpected": "field"})


def test_tool_call_payload_missing_tool_name_is_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_event_payload("tool_call", {"arguments": {}})


def test_tool_result_payload_invalid_status_is_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_event_payload(
            "tool_result", {"tool_name": "search", "status": "maybe", "result": "x"}
        )


def test_context_payload_missing_content_is_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_event_payload("context", {"source": "kb-1"})


# --- oversize fields ---


def test_prompt_text_over_the_length_bound_is_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_event_payload("prompt", {"text": "x" * 16_001})


def test_prompt_text_at_the_length_bound_is_accepted() -> None:
    result = validate_event_payload("prompt", {"text": "x" * 16_000})
    assert isinstance(result, PromptPayload)


def test_tool_call_arguments_over_the_key_count_bound_is_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_event_payload(
            "tool_call",
            {"tool_name": "search", "arguments": {f"k{i}": i for i in range(33)}},
        )


def test_context_content_over_the_length_bound_is_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_event_payload("context", {"source": "s", "content": "x" * 32_001})


def test_output_text_over_the_length_bound_is_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_event_payload("output", {"text": "x" * 16_001})


def test_tool_result_over_the_length_bound_is_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_event_payload(
            "tool_result",
            {"tool_name": "search", "status": "success", "result": "x" * 32_001},
        )
