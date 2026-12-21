"""AG-T025 evidence: "Distributed trace demonstration" - proves
organization_id/correlation_id/session_id/action_id, and the OpenTelemetry
trace_id, all survive unchanged across all four legs the task names:
gateway -> API -> worker -> evidence.

Builds on the AG-T010 fixture in `test_observability_trace.py` (which
already spans API -> worker for `correlation_id`/`trace_id` alone) by
adding the gateway as the first hop and by propagating the two additional
identifiers `GatewayEnvelope` (AG-T023) introduced: `session_id` and
`action_id`. As in that fixture, all three services' independently
configured `TracerProvider`s export to one shared `InMemorySpanExporter` so
the parent/child span relationship - not just an incidentally-equal id - is
what's being asserted on.

Importing `backend/` and `gateway/`'s real code side by side needs one extra
piece of care beyond what `test_observability_trace.py` needed: both
services structure their code as a package literally named `app` (`app.
core.observability`, `app.schemas.*`, ...), since each is its own
independently-deployed process that never imports the other's `app` package
in production. Python's import system caches modules by name, so importing
`app.core.observability` with `gateway/` on `sys.path` and then again with
`backend/` on `sys.path` would, without `_reset_app_modules`, resolve the
second import to the module already cached from the first - silently
running the wrong service's code under the alias meant for the other one.
Evicting `sys.modules["app"]` and everything under it before each service's
import forces a genuinely fresh import from whichever root is on `sys.path`
at that moment.
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
GATEWAY_ROOT = REPO_ROOT / "gateway"
WORKERS_ROOT = REPO_ROOT / "workers"


def _reset_app_modules() -> None:
    for cached_name in list(sys.modules):
        if cached_name == "app" or cached_name.startswith("app."):
            del sys.modules[cached_name]


sys.path.insert(0, str(GATEWAY_ROOT))
_reset_app_modules()
import app.core.observability as gateway_observability  # noqa: E402
from app.schemas.envelope import GatewayEnvelope  # noqa: E402

sys.path.remove(str(GATEWAY_ROOT))

sys.path.insert(0, str(BACKEND_ROOT))
_reset_app_modules()
import app.core.observability as backend_observability  # noqa: E402

sys.path.remove(str(BACKEND_ROOT))

if str(WORKERS_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKERS_ROOT))
import observability as worker_observability  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (  # noqa: E402
    InMemorySpanExporter,
)
from worker import run_gateway_event_job  # noqa: E402


def _build_envelope() -> GatewayEnvelope:
    return GatewayEnvelope(
        organization_id=uuid.uuid4(),
        correlation_id="corr-e2e-1",
        session_id="sess-e2e-1",
        action_id="act-e2e-1",
        event_type="tool_call",
        payload={"tool": "search", "query": "benign lookup"},
    )


def test_ids_and_trace_survive_gateway_api_worker_and_evidence() -> None:
    shared_exporter = InMemorySpanExporter()

    gateway_provider = gateway_observability.configure_tracing(
        "agentguard-gateway-fixture", exporter=shared_exporter
    )
    gateway_tracer = gateway_provider.get_tracer("agentguard-gateway-fixture")
    api_provider = backend_observability.configure_tracing(
        "agentguard-api-fixture", exporter=shared_exporter
    )
    api_tracer = api_provider.get_tracer("agentguard-api-fixture")
    worker_provider = worker_observability.configure_tracing(
        "agentguard-worker-fixture", exporter=shared_exporter
    )
    worker_tracer = worker_provider.get_tracer("agentguard-worker-fixture")

    envelope = _build_envelope()

    # --- Gateway leg: assigns/validates the envelope, then hands off to
    # the (in-process, per ADR-0002) API leg. ---
    api_kwargs: dict[str, str] = {
        "organization_id": str(envelope.organization_id),
        "correlation_id": envelope.correlation_id,
        "session_id": envelope.session_id,
        "action_id": envelope.action_id,
        "event_type": envelope.event_type,
    }
    with gateway_tracer.start_as_current_span("POST /v1/proxy") as gateway_span:
        gateway_observability.bind_organization_id(str(envelope.organization_id))
        gateway_observability.bind_correlation_id(envelope.correlation_id)
        gateway_observability.bind_session_id(envelope.session_id)
        gateway_observability.bind_action_id(envelope.action_id)
        gateway_observability.inject_trace_context(api_kwargs)
        gateway_trace_id = format(gateway_span.get_span_context().trace_id, "032x")
        gateway_span_id = gateway_span.get_span_context().span_id

    # --- API leg: records the event via backend domain services, then
    # enqueues the worker job that will persist it (as the future outbox,
    # AG-T032, eventually will). ---
    worker_kwargs: dict[str, str] = dict(api_kwargs)
    api_parent_context = backend_observability.extract_trace_context(api_kwargs)
    with api_tracer.start_as_current_span(
        "api.record_event", context=api_parent_context
    ) as api_span:
        backend_observability.bind_organization_id(api_kwargs["organization_id"])
        backend_observability.bind_correlation_id(api_kwargs["correlation_id"])
        backend_observability.bind_session_id(api_kwargs["session_id"])
        backend_observability.bind_action_id(api_kwargs["action_id"])
        backend_observability.inject_trace_context(worker_kwargs)
        api_span_id = api_span.get_span_context().span_id

    # --- Worker leg: processes the job, produces the evidence record. ---
    evidence = run_gateway_event_job(worker_kwargs, tracer=worker_tracer)

    # --- Evidence leg: the worker's return value is what a real outbox
    # write would persist - assert every id (and the trace id) made it
    # through unchanged. ---
    assert evidence["organization_id"] == str(envelope.organization_id)
    assert evidence["correlation_id"] == envelope.correlation_id
    assert evidence["session_id"] == envelope.session_id
    assert evidence["action_id"] == envelope.action_id
    assert evidence["event_type"] == envelope.event_type
    assert evidence["trace_id"] == gateway_trace_id

    spans_by_name = {s.name: s for s in shared_exporter.get_finished_spans()}
    assert set(spans_by_name) == {"POST /v1/proxy", "api.record_event", "worker.record_event"}

    for span in spans_by_name.values():
        assert format(span.context.trace_id, "032x") == gateway_trace_id

    api_span_recorded = spans_by_name["api.record_event"]
    worker_span_recorded = spans_by_name["worker.record_event"]
    assert api_span_recorded.parent is not None
    assert api_span_recorded.parent.span_id == gateway_span_id
    assert worker_span_recorded.parent is not None
    assert worker_span_recorded.parent.span_id == api_span_id

    # Different services, independently configured providers - the shared
    # trace_id (not a shared provider) is what ties them together.
    assert spans_by_name["POST /v1/proxy"].resource.attributes["service.name"] == (
        "agentguard-gateway-fixture"
    )
    assert api_span_recorded.resource.attributes["service.name"] == "agentguard-api-fixture"
    assert worker_span_recorded.resource.attributes["service.name"] == "agentguard-worker-fixture"


def test_two_independent_envelopes_produce_two_independent_traces_and_evidence() -> None:
    shared_exporter = InMemorySpanExporter()
    gateway_provider = gateway_observability.configure_tracing(
        "agentguard-gateway-fixture", exporter=shared_exporter
    )
    gateway_tracer = gateway_provider.get_tracer("agentguard-gateway-fixture")
    worker_provider = worker_observability.configure_tracing(
        "agentguard-worker-fixture", exporter=shared_exporter
    )
    worker_tracer = worker_provider.get_tracer("agentguard-worker-fixture")

    trace_ids: set[str] = set()
    for i in range(2):
        envelope = GatewayEnvelope(
            organization_id=uuid.uuid4(),
            correlation_id=f"corr-{i}",
            session_id=f"sess-{i}",
            action_id=f"act-{i}",
            event_type="prompt",
        )
        worker_kwargs: dict[str, str] = {
            "organization_id": str(envelope.organization_id),
            "correlation_id": envelope.correlation_id,
            "session_id": envelope.session_id,
            "action_id": envelope.action_id,
            "event_type": envelope.event_type,
        }
        with gateway_tracer.start_as_current_span(f"POST /v1/proxy/{i}"):
            gateway_observability.inject_trace_context(worker_kwargs)

        evidence = run_gateway_event_job(worker_kwargs, tracer=worker_tracer)
        assert evidence["correlation_id"] == f"corr-{i}"
        assert evidence["session_id"] == f"sess-{i}"
        assert evidence["action_id"] == f"act-{i}"
        trace_ids.add(evidence["trace_id"])

    assert len(trace_ids) == 2
