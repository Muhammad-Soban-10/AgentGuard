"""AG-T010 evidence: structured logging, tracing and correlation-id
propagation for the worker service. See `backend/tests/test_observability.py`
for the sibling coverage on the API side.
"""

from __future__ import annotations

import json
import logging

from observability import (
    bind_correlation_id,
    configure_logging,
    configure_tracing,
    current_correlation_id,
    extract_trace_context,
    inject_trace_context,
    new_correlation_id,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


def test_new_correlation_id_generates_distinct_values() -> None:
    assert new_correlation_id() != new_correlation_id()


def test_bind_and_current_correlation_id_round_trip() -> None:
    bind_correlation_id("corr-worker-abc")
    assert current_correlation_id() == "corr-worker-abc"


def test_configure_tracing_produces_spans_on_the_given_exporter() -> None:
    exporter = InMemorySpanExporter()
    provider = configure_tracing("test-worker", exporter=exporter)
    tracer = provider.get_tracer("test")

    with tracer.start_as_current_span("unit.span"):
        pass

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].resource.attributes["service.name"] == "test-worker"


def test_extract_of_a_carrier_written_elsewhere_continues_the_same_trace() -> None:
    exporter = InMemorySpanExporter()
    provider = configure_tracing("test-worker", exporter=exporter)
    tracer = provider.get_tracer("test")

    carrier: dict[str, str] = {}
    with tracer.start_as_current_span("enqueue.span") as enqueue_span:
        inject_trace_context(carrier)
        enqueue_trace_id = enqueue_span.get_span_context().trace_id

    with tracer.start_as_current_span(
        "worker.span", context=extract_trace_context(carrier)
    ) as worker_span:
        assert worker_span.get_span_context().trace_id == enqueue_trace_id


def test_configure_logging_emits_single_line_json_with_context_fields(capsys) -> None:  # type: ignore[no-untyped-def]
    configure_logging("test-worker", level="INFO")
    bind_correlation_id("corr-worker-log-test")

    logging.getLogger("test.worker.logger").info("hello from worker")

    captured = capsys.readouterr()
    lines = [line for line in captured.err.splitlines() if line.strip()]
    assert len(lines) == 1

    payload = json.loads(lines[0])
    assert payload["message"] == "hello from worker"
    assert payload["service"] == "test-worker"
    assert payload["correlation_id"] == "corr-worker-log-test"
