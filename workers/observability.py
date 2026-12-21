"""Structured logging, distributed tracing and correlation-id propagation for
the worker service (AG-T010).

Mirrors `backend/app/core/observability.py` / `gateway/app/core/
observability.py` (workers is a separate deployable process per ADR-0005,
so it keeps its own copy rather than importing another service's package),
minus the ASGI middleware - workers has no inbound HTTP requests, only jobs
picked up from Redis. What it adds instead is the *receiving* half of trace
propagation: `extract_trace_context` reads the `traceparent` a caller wrote
into a job's kwargs via `inject_trace_context` (API/gateway side) so a span
started here becomes a child of the span that enqueued the job - see
`worker.py::run_traced_job` and `tests/integration/test_observability_trace.py`
for the fixture proving the two ends connect.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping, MutableMapping
from contextvars import ContextVar

from opentelemetry import context as otel_context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.trace import Span
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

SERVICE_NAME = "agentguard-worker"

_propagator = TraceContextTextMapPropagator()

_correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)
_organization_id: ContextVar[str | None] = ContextVar("organization_id", default=None)
# AG-T025: see `backend/app/core/observability.py`'s module docstring
# addendum for what session_id/action_id mean and why they're propagated
# alongside correlation_id/organization_id.
_session_id: ContextVar[str | None] = ContextVar("session_id", default=None)
_action_id: ContextVar[str | None] = ContextVar("action_id", default=None)


def new_correlation_id() -> str:
    return uuid.uuid4().hex


def bind_correlation_id(correlation_id: str) -> None:
    _correlation_id.set(correlation_id)


def current_correlation_id() -> str | None:
    return _correlation_id.get()


def bind_organization_id(organization_id: str) -> None:
    _organization_id.set(organization_id)


def current_organization_id() -> str | None:
    return _organization_id.get()


def bind_session_id(session_id: str) -> None:
    _session_id.set(session_id)


def current_session_id() -> str | None:
    return _session_id.get()


def bind_action_id(action_id: str) -> None:
    _action_id.set(action_id)


def current_action_id() -> str | None:
    return _action_id.get()


class _ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = current_correlation_id() or "-"
        record.session_id = current_session_id() or "-"
        record.action_id = current_action_id() or "-"
        span = trace_current_span()
        span_context = span.get_span_context() if span is not None else None
        if span_context is not None and span_context.is_valid:
            record.trace_id = format(span_context.trace_id, "032x")
            record.span_id = format(span_context.span_id, "016x")
        else:
            record.trace_id = "-"
            record.span_id = "-"
        return True


def trace_current_span() -> Span | None:
    from opentelemetry import trace as _trace

    span = _trace.get_current_span()
    return span if span is not None and span.get_span_context().is_valid else None


def configure_logging(service_name: str, level: str = "INFO") -> None:
    """See `backend/app/core/observability.py::configure_logging` for the
    full rationale (idempotent, replaces handlers, runs once at startup)."""
    try:
        from pythonjsonlogger.json import JsonFormatter
    except ImportError:  # pragma: no cover - exercised only on python-json-logger 2.x
        from pythonjsonlogger.jsonlogger import JsonFormatter

    handler = logging.StreamHandler()
    formatter = JsonFormatter(
        "%(asctime)s %(levelname)s %(name)s %(service)s %(correlation_id)s "
        "%(session_id)s %(action_id)s %(trace_id)s %(span_id)s %(message)s",
        rename_fields={"levelname": "level", "asctime": "timestamp"},
    )
    handler.setFormatter(formatter)
    handler.addFilter(_ContextFilter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)

    def _add_service(record: logging.LogRecord) -> bool:
        record.service = service_name
        return True

    handler.addFilter(_add_service)


def build_span_exporter(otlp_endpoint: str | None) -> SpanExporter:
    """Pick the span exporter for this process.

    With `OTEL_EXPORTER_OTLP_ENDPOINT` set (spec Appendix A.1), spans go to a
    real collector over OTLP/HTTP and are batched; with it unset - the local
    default - `ConsoleSpanExporter` keeps them visible on stdout so nothing
    is silently dropped. See `backend/app/core/observability.py` for the
    canonical version of this reasoning.
    """
    if not otlp_endpoint:
        return ConsoleSpanExporter()
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    except ImportError as exc:  # pragma: no cover - environment-dependent
        # Fail with an actionable message rather than a bare ImportError:
        # the endpoint was configured deliberately, so silently falling back
        # to console spans would hide the fact that traces are going nowhere.
        raise RuntimeError(
            "OTEL_EXPORTER_OTLP_ENDPOINT is set but the OTLP exporter is not "
            "installed. Install 'opentelemetry-exporter-otlp-proto-http' (it is "
            "already listed in this service's requirements.txt), or unset the "
            "variable to fall back to console spans."
        ) from exc

    return OTLPSpanExporter(endpoint=f"{otlp_endpoint.rstrip('/')}/v1/traces")


def configure_tracing(
    service_name: str,
    exporter: SpanExporter | None = None,
    *,
    otlp_endpoint: str | None = None,
) -> TracerProvider:
    """See `backend/app/core/observability.py::configure_tracing` - same
    contract, same reasoning. An explicit `exporter` always wins; it is the
    seam every test uses to attach an in-memory exporter.
    """
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        return provider
    resolved = build_span_exporter(otlp_endpoint)
    processor = BatchSpanProcessor(resolved) if otlp_endpoint else SimpleSpanProcessor(resolved)
    provider.add_span_processor(processor)
    return provider


def inject_trace_context(carrier: MutableMapping[str, str]) -> MutableMapping[str, str]:
    _propagator.inject(carrier)
    return carrier


def extract_trace_context(carrier: Mapping[str, str]) -> otel_context.Context:
    return _propagator.extract(carrier)


__all__ = [
    "SERVICE_NAME",
    "bind_action_id",
    "bind_correlation_id",
    "bind_organization_id",
    "bind_session_id",
    "configure_logging",
    "build_span_exporter",
    "configure_tracing",
    "current_action_id",
    "current_correlation_id",
    "current_organization_id",
    "current_session_id",
    "extract_trace_context",
    "inject_trace_context",
    "new_correlation_id",
    "trace_current_span",
]
