"""AG-T010 evidence: "CI run and trace spanning API -> worker fixture."

Drives both ends of the AG-T010 tracing baseline together in one process:
- the API side (`backend/app/core/observability.py`) starts a span the same
  way `ObservabilityMiddleware` does while handling a request, and injects
  it into a plain dict shaped like an Arq job payload (ADR-0005's job
  schema: `correlation_id` plus whatever fields a real job needs);
- the worker side (`workers/worker.py::run_traced_job`) reads that dict the
  way a real job handler will once picked up off the queue, and continues
  the same trace.

Both a real `TracerProvider` (backend's and the worker's own, each built via
that service's own `configure_tracing`) export to the *same*
`InMemorySpanExporter` instance, so the two independently-configured
providers' spans land in one place to assert on - this is what proves the
propagation actually crosses the service boundary rather than each side
just trivially agreeing with itself.

`backend/` and `workers/` are separate deployable services (ADR-0002,
ADR-0005) with their own requirements.txt and their own CI matrix legs, so
neither is on `sys.path` by default here; add both explicitly, the same
way `database/migrations/env.py` adds `backend/` for Alembic (AG-T008).
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
for _service_root in (REPO_ROOT / "backend", REPO_ROOT / "workers"):
    if str(_service_root) not in sys.path:
        sys.path.insert(0, str(_service_root))

import observability as worker_observability  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (  # noqa: E402
    InMemorySpanExporter,
)
from worker import run_traced_job  # noqa: E402

import app.core.observability as backend_observability  # noqa: E402


def test_trace_started_handling_an_api_request_continues_in_the_worker_job() -> None:
    shared_exporter = InMemorySpanExporter()

    api_provider = backend_observability.configure_tracing(
        "agentguard-api-fixture", exporter=shared_exporter
    )
    api_tracer = api_provider.get_tracer("agentguard-api-fixture")
    worker_provider = worker_observability.configure_tracing(
        "agentguard-worker-fixture", exporter=shared_exporter
    )
    worker_tracer = worker_provider.get_tracer("agentguard-worker-fixture")

    # --- API side: handling a request, then enqueuing a job for it. ---
    job_kwargs: dict[str, str] = {"correlation_id": "corr-fixture-e2e"}
    with api_tracer.start_as_current_span("POST /api/v1/jobs") as api_span:
        backend_observability.inject_trace_context(job_kwargs)
        api_trace_id = format(api_span.get_span_context().trace_id, "032x")
        api_span_id = api_span.get_span_context().span_id

    # --- Worker side: a job picked up off the queue, processed. ---
    result = run_traced_job(
        {**job_kwargs, "job_id": "job-e2e-1", "type": "fixture"},
        tracer=worker_tracer,
    )

    # The worker's own return value proves it saw the same trace.
    assert result["status"] == "completed"
    assert result["trace_id"] == api_trace_id
    assert result["correlation_id"] == "corr-fixture-e2e"

    # The exported spans prove it independently, at the OpenTelemetry level:
    # one trace, two services, a real parent/child span relationship.
    spans_by_name = {s.name: s for s in shared_exporter.get_finished_spans()}
    assert set(spans_by_name) == {"POST /api/v1/jobs", "worker.process_job"}

    api_span_recorded = spans_by_name["POST /api/v1/jobs"]
    worker_span_recorded = spans_by_name["worker.process_job"]

    assert format(worker_span_recorded.context.trace_id, "032x") == api_trace_id
    assert format(api_span_recorded.context.trace_id, "032x") == api_trace_id
    assert worker_span_recorded.parent is not None
    assert worker_span_recorded.parent.span_id == api_span_id

    # Both spans came from different, independently-configured providers
    # (different `service.name` resources) - the shared trace_id is the
    # thing tying them together, not a shared provider.
    assert api_span_recorded.resource.attributes["service.name"] == "agentguard-api-fixture"
    assert worker_span_recorded.resource.attributes["service.name"] == "agentguard-worker-fixture"


def test_two_independent_requests_produce_two_independent_traces() -> None:
    shared_exporter = InMemorySpanExporter()
    api_provider = backend_observability.configure_tracing(
        "agentguard-api-fixture", exporter=shared_exporter
    )
    api_tracer = api_provider.get_tracer("agentguard-api-fixture")
    worker_provider = worker_observability.configure_tracing(
        "agentguard-worker-fixture", exporter=shared_exporter
    )
    worker_tracer = worker_provider.get_tracer("agentguard-worker-fixture")

    trace_ids: set[str] = set()
    for i in range(2):
        job_kwargs: dict[str, str] = {"correlation_id": f"corr-{i}"}
        with api_tracer.start_as_current_span(f"POST /api/v1/jobs/{i}"):
            backend_observability.inject_trace_context(job_kwargs)

        result = run_traced_job(
            {**job_kwargs, "job_id": f"job-{i}", "type": "fixture"},
            tracer=worker_tracer,
        )
        trace_ids.add(result["trace_id"])

    assert len(trace_ids) == 2
