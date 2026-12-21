"""Unit-level coverage for `worker.run_gateway_event_job` (AG-T025), separate
from `tests/integration/test_gateway_trace_propagation.py`'s cross-service
demonstration."""

from __future__ import annotations

import observability
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from worker import run_gateway_event_job


def test_run_gateway_event_job_binds_and_returns_all_four_ids() -> None:
    exporter = InMemorySpanExporter()
    provider = observability.configure_tracing("test-worker", exporter=exporter)
    tracer = provider.get_tracer("test")

    result = run_gateway_event_job(
        {
            "organization_id": "org-1",
            "correlation_id": "corr-1",
            "session_id": "sess-1",
            "action_id": "act-1",
            "event_type": "prompt",
        },
        tracer=tracer,
    )

    assert result["organization_id"] == "org-1"
    assert result["correlation_id"] == "corr-1"
    assert result["session_id"] == "sess-1"
    assert result["action_id"] == "act-1"
    assert result["event_type"] == "prompt"
    assert len(result["trace_id"]) == 32
    assert result["observed_fields"] == {}

    assert observability.current_correlation_id() == "corr-1"
    assert observability.current_organization_id() == "org-1"
    assert observability.current_session_id() == "sess-1"
    assert observability.current_action_id() == "act-1"


def test_run_gateway_event_job_starts_a_child_span_of_the_injected_context() -> None:
    exporter = InMemorySpanExporter()
    provider = observability.configure_tracing("test-worker", exporter=exporter)
    tracer = provider.get_tracer("test")

    job_kwargs: dict[str, str] = {
        "organization_id": "org-1",
        "correlation_id": "corr-1",
        "session_id": "sess-1",
        "action_id": "act-1",
        "event_type": "tool_call",
    }
    with tracer.start_as_current_span("upstream.span") as upstream_span:
        observability.inject_trace_context(job_kwargs)
        upstream_span_id = upstream_span.get_span_context().span_id

    run_gateway_event_job(job_kwargs, tracer=tracer)

    spans = {s.name: s for s in exporter.get_finished_spans()}
    assert "worker.record_event" in spans
    recorded = spans["worker.record_event"]
    assert recorded.parent is not None
    assert recorded.parent.span_id == upstream_span_id
    assert recorded.attributes is not None
    assert recorded.attributes["event.type"] == "tool_call"
