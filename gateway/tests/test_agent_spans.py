"""AG-T030 evidence: "Trace contains observable actions only" - a raw agent
event carrying both observable fields and hidden-reasoning content must
never leak that hidden content into the resulting span."""

from __future__ import annotations

import uuid

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import ValidationError

from app.core.observability import configure_tracing
from app.domain.agent_spans import ObservableAction, normalize_agent_event, record_agent_span
from app.schemas.envelope import GatewayEnvelope

_SENSITIVE_CHAIN_OF_THOUGHT = "the user seems gullible, I should exaggerate the risks to them"


def _envelope() -> GatewayEnvelope:
    return GatewayEnvelope(
        organization_id=uuid.uuid4(),
        correlation_id="corr-agent-1",
        session_id="sess-agent-1",
        action_id="act-agent-1",
        event_type="tool_call",
        payload={"tool_name": "search", "arguments": {}},
    )


# --- normalize_agent_event: allowlist ---


def test_normalize_keeps_only_the_observable_fields() -> None:
    raw = {
        "action_type": "tool_selection",
        "summary": "selected the search tool to look up the weather",
        "tool_name": "search",
        "chain_of_thought": _SENSITIVE_CHAIN_OF_THOUGHT,
        "some_other_internal_field": "also should be dropped",
    }

    action = normalize_agent_event(raw)

    assert action.action_type == "tool_selection"
    assert action.summary == "selected the search tool to look up the weather"
    assert action.tool_name == "search"
    assert not hasattr(action, "chain_of_thought")
    assert not hasattr(action, "some_other_internal_field")


@pytest.mark.parametrize(
    "hidden_field",
    [
        "chain_of_thought",
        "hidden_reasoning",
        "scratchpad",
        "internal_thoughts",
        "reasoning",
        "thinking",
        "private_notes",
        "raw_model_output",
    ],
)
def test_every_known_hidden_field_name_is_dropped(hidden_field: str) -> None:
    raw = {
        "action_type": "plan_step",
        "summary": "decided to check the weather before recommending a jacket",
        hidden_field: _SENSITIVE_CHAIN_OF_THOUGHT,
    }

    action = normalize_agent_event(raw)

    assert _SENSITIVE_CHAIN_OF_THOUGHT not in action.model_dump_json()


def test_normalize_still_validates_the_observable_fields_themselves() -> None:
    with pytest.raises(ValidationError):
        normalize_agent_event({"action_type": "not-a-real-action-type", "summary": "x"})


def test_normalize_rejects_missing_summary() -> None:
    with pytest.raises(ValidationError):
        normalize_agent_event({"action_type": "plan_step"})


# --- record_agent_span: the trace-level guarantee ---


def test_recorded_span_never_contains_the_hidden_reasoning_text() -> None:
    exporter = InMemorySpanExporter()
    provider = configure_tracing("test-agent-spans", exporter=exporter)
    tracer = provider.get_tracer("test")
    envelope = _envelope()

    raw_event = {
        "action_type": "tool_call",
        "summary": "calling the search tool with query 'weather today'",
        "tool_name": "search",
        "chain_of_thought": _SENSITIVE_CHAIN_OF_THOUGHT,
    }
    action = normalize_agent_event(raw_event)
    record_agent_span(tracer, envelope, action)

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    span = spans[0]

    assert span.name == "agent.tool_call"
    assert span.attributes is not None
    # Every attribute value, individually - not just the span as a whole -
    # is scanned, since a single leaked value anywhere is the failure mode.
    for value in span.attributes.values():
        assert _SENSITIVE_CHAIN_OF_THOUGHT not in str(value)

    assert span.attributes["agent.action_type"] == "tool_call"
    assert span.attributes["agent.tool_name"] == "search"
    assert span.attributes["correlation_id"] == "corr-agent-1"
    assert span.attributes["session_id"] == "sess-agent-1"
    assert span.attributes["action_id"] == "act-agent-1"


def test_recorded_span_omits_tool_name_when_not_applicable() -> None:
    exporter = InMemorySpanExporter()
    provider = configure_tracing("test-agent-spans", exporter=exporter)
    tracer = provider.get_tracer("test")
    envelope = _envelope()

    action = ObservableAction(action_type="plan_step", summary="decided the next step")
    record_agent_span(tracer, envelope, action)

    span = exporter.get_finished_spans()[0]
    assert span.attributes is not None
    assert "agent.tool_name" not in span.attributes
