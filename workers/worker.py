import logging
import time
from collections.abc import Mapping
from typing import Any

import observability
import redis
from evidence import EvidenceRecord, build_evidence_record
from metrics import record_heartbeat, record_job_processed
from opentelemetry.trace import Tracer
from settings import settings

REDIS_URL = settings.redis_url
client = redis.from_url(REDIS_URL)

observability.configure_logging(observability.SERVICE_NAME, level=settings.log_level)
_TRACER_PROVIDER = observability.configure_tracing(
    observability.SERVICE_NAME,
    otlp_endpoint=settings.otel_exporter_otlp_endpoint or None,
)
_TRACER = _TRACER_PROVIDER.get_tracer(observability.SERVICE_NAME)

logger = logging.getLogger(__name__)


def heartbeat_once() -> None:
    """Write a single heartbeat key. Isolated so it is unit-testable without the loop."""
    client.set("agentguard:starter:worker:last_seen", str(time.time()), ex=60)
    record_heartbeat(time.time())


def run_forever(poll_seconds: int = 15) -> None:
    """Starter heartbeat loop. Real Arq job definitions replace this in later phases
    (ADR-0005) — this only proves the worker container starts and can reach Redis.
    """
    print("AgentGuard starter worker is running.")
    while True:
        try:
            heartbeat_once()
            print("worker heartbeat")
        except Exception as exc:
            print(f"worker degraded: {type(exc).__name__}")
        time.sleep(poll_seconds)


def run_traced_job(
    job_kwargs: Mapping[str, Any], *, tracer: Tracer | None = None
) -> dict[str, Any]:
    """Fixture job handler proving a trace started on the API/gateway side
    continues here (AG-T010 evidence: "CI run and trace spanning API ->
    worker fixture").

    `job_kwargs` is shaped like a real Arq job payload per ADR-0005's job
    schema (a `correlation_id` field, plus whatever the propagator wrote via
    `inject_trace_context` on the enqueuing side - a `traceparent` entry).
    Real job handlers (AG-T090+) will follow this same shape; this one only
    demonstrates the observability wiring, not a real background task.
    """
    active_tracer = tracer or _TRACER

    correlation_id = str(job_kwargs.get("correlation_id") or observability.new_correlation_id())
    observability.bind_correlation_id(correlation_id)

    parent_context = observability.extract_trace_context(job_kwargs)
    with active_tracer.start_as_current_span("worker.process_job", context=parent_context) as span:
        job_id = str(job_kwargs.get("job_id", ""))
        job_type = str(job_kwargs.get("type", "fixture"))
        span.set_attribute("job.id", job_id)
        span.set_attribute("job.type", job_type)
        span.set_attribute("correlation_id", correlation_id)
        trace_id = format(span.get_span_context().trace_id, "032x")

        logger.info(
            "worker job processed",
            extra={"job_id": job_id, "job_type": job_type},
        )

    record_job_processed(job_type, "success")

    return {
        "job_id": job_id,
        "status": "completed",
        "trace_id": trace_id,
        "correlation_id": correlation_id,
    }


def run_gateway_event_job(
    job_kwargs: Mapping[str, Any], *, tracer: Tracer | None = None
) -> dict[str, Any]:
    """Process a gateway-observed event job and return its `EvidenceRecord`
    (AG-T025 evidence: "Propagate request/session/action IDs across
    gateway, API, worker and evidence" - this is the "evidence" leg).

    `job_kwargs` carries everything `GatewayEnvelope` (AG-T023) assigned or
    validated on the gateway side, plus whatever earlier leg's
    `inject_trace_context` wrote as a `traceparent` entry: `organization_id`,
    `correlation_id`, `session_id`, `action_id`, `event_type`. All four ids
    are bound into this worker's own context vars (so its own log lines
    carry them too, the same way the gateway's and API's do) and copied
    verbatim into the returned evidence record - proving they survived the
    gateway -> API -> worker hop unchanged, alongside the OpenTelemetry
    trace id proving the *span* hierarchy also survived it.
    """
    active_tracer = tracer or _TRACER

    correlation_id = str(job_kwargs.get("correlation_id") or observability.new_correlation_id())
    organization_id = str(job_kwargs.get("organization_id", ""))
    session_id = str(job_kwargs.get("session_id", ""))
    action_id = str(job_kwargs.get("action_id", ""))
    event_type = str(job_kwargs.get("event_type", "unknown"))

    observability.bind_correlation_id(correlation_id)
    observability.bind_organization_id(organization_id)
    observability.bind_session_id(session_id)
    observability.bind_action_id(action_id)

    parent_context = observability.extract_trace_context(job_kwargs)
    with active_tracer.start_as_current_span("worker.record_event", context=parent_context) as span:
        span.set_attribute("correlation_id", correlation_id)
        span.set_attribute("organization_id", organization_id)
        span.set_attribute("session_id", session_id)
        span.set_attribute("action_id", action_id)
        span.set_attribute("event.type", event_type)
        trace_id = format(span.get_span_context().trace_id, "032x")

        logger.info("gateway event recorded", extra={"event_type": event_type})

    record_job_processed(event_type, "success")

    evidence: EvidenceRecord = build_evidence_record(
        organization_id=organization_id,
        correlation_id=correlation_id,
        session_id=session_id,
        action_id=action_id,
        trace_id=trace_id,
        event_type=event_type,
    )
    return evidence.as_dict()


if __name__ == "__main__":
    run_forever()
