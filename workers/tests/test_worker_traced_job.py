"""AG-T010 evidence: the worker-side half of the API -> worker trace fixture.

`worker.run_traced_job` is what a real job handler enqueued by the API/
gateway will look like once real background jobs land (AG-T090+): it reads
the `traceparent` a caller wrote into the job's kwargs and continues that
same trace. This test exercises it standalone (within the workers package);
`tests/integration/test_observability_trace.py` at the repo root is the
fixture that drives both the "API" side (backend's observability module)
and this worker function together and asserts they share one trace_id.
"""

from __future__ import annotations

import observability
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from worker import run_traced_job


def test_run_traced_job_with_no_inbound_trace_starts_a_fresh_trace() -> None:
    exporter = InMemorySpanExporter()
    provider = observability.configure_tracing("test-worker", exporter=exporter)
    tracer = provider.get_tracer("test")

    result = run_traced_job({"job_id": "job-1", "type": "fixture"}, tracer=tracer)

    assert result["status"] == "completed"
    assert result["job_id"] == "job-1"
    assert len(result["trace_id"]) == 32

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].name == "worker.process_job"
    assert spans[0].parent is None


def test_run_traced_job_continues_a_trace_started_by_the_enqueuing_caller() -> None:
    exporter = InMemorySpanExporter()
    provider = observability.configure_tracing("test-worker", exporter=exporter)
    tracer = provider.get_tracer("test")

    carrier: dict[str, str] = {"correlation_id": "corr-xyz"}
    with tracer.start_as_current_span("enqueue.span") as enqueue_span:
        observability.inject_trace_context(carrier)
        enqueue_trace_id = format(enqueue_span.get_span_context().trace_id, "032x")
        enqueue_span_id = enqueue_span.get_span_context().span_id

    job_kwargs = {**carrier, "job_id": "job-2", "type": "fixture"}
    result = run_traced_job(job_kwargs, tracer=tracer)

    assert result["trace_id"] == enqueue_trace_id
    assert result["correlation_id"] == "corr-xyz"

    worker_spans = [s for s in exporter.get_finished_spans() if s.name == "worker.process_job"]
    assert len(worker_spans) == 1
    assert worker_spans[0].parent is not None
    assert worker_spans[0].parent.span_id == enqueue_span_id


def test_run_traced_job_generates_a_correlation_id_when_none_is_supplied() -> None:
    exporter = InMemorySpanExporter()
    provider = observability.configure_tracing("test-worker", exporter=exporter)
    tracer = provider.get_tracer("test")

    result = run_traced_job({"job_id": "job-3"}, tracer=tracer)

    assert result["correlation_id"]
