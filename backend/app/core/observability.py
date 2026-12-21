"""Structured logging, distributed tracing and correlation-id propagation (AG-T010).

Three concerns live together here because they share the same request-scoped
context:

- **Structured logging**: every log line is a single JSON object (via
  `python-json-logger`) carrying `correlation_id`, `trace_id` and `span_id`,
  so log lines for one request/job can be grepped/joined without a log
  aggregator doing anything clever.
- **Tracing**: real OpenTelemetry SDK spans (not a hand-rolled stand-in).
  `configure_tracing()` returns a `TracerProvider` the caller holds onto and
  passes explicitly wherever a tracer is needed - this module deliberately
  never calls `opentelemetry.trace.set_tracer_provider()` (the process-wide
  global), because that registration is a one-shot event per process
  ("Overriding of current TracerProvider is not allowed"): a second call
  would silently no-op, which would make tests that want their own isolated
  provider (backed by an in-memory exporter) unable to observe the spans
  they create. Explicit provider passing sidesteps that entirely and keeps
  every test hermetic.
- **Correlation-id propagation across the API -> worker boundary**: the
  gateway/API assigns a correlation id per ADR-0002 ("assign
  correlation/session/action IDs"); ADR-0005's job schema requires every
  job payload to carry `correlation_id`. `inject_trace_context`/
  `extract_trace_context` use the W3C `traceparent` format (via
  OpenTelemetry's standard propagator) so a span started while handling an
  HTTP request and a span started later while a worker processes the job
  enqueued for that request share one `trace_id` - see
  `workers/observability.py` and `workers/worker.py::run_traced_job` for the
  worker side, and `tests/integration/test_observability_trace.py` for the
  fixture that proves the two ends actually connect.

Exporting to a real collector is configuration, not code: set
`OTEL_EXPORTER_OTLP_ENDPOINT` (spec Appendix A.1) and `configure_tracing`
switches to a batched OTLP/HTTP exporter; leave it unset and
`ConsoleSpanExporter` remains the honest local default (spans are visible on
stdout, nothing is silently dropped). `docker-compose.yml` ships an
`otel-collector` service wired to that variable. Any exporter can still be
injected directly via `configure_tracing(..., exporter=...)`, which is the
seam every test uses.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping, MutableMapping
from contextvars import ContextVar
from typing import Any

from opentelemetry import context as otel_context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.trace import Span, Tracer
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from starlette.requests import Request
from starlette.types import ASGIApp

from app.core.metrics import record_http_request

SERVICE_NAME = "agentguard-api"

_propagator = TraceContextTextMapPropagator()

_correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)
_organization_id: ContextVar[str | None] = ContextVar("organization_id", default=None)
# Spec §5.5: every error envelope carries a `request_id`. Deliberately NOT
# the same value as `correlation_id`: a correlation id may be supplied by
# the caller (`X-Correlation-Id`) and deliberately spans a whole
# gateway -> API -> worker chain, whereas a request id is always assigned by
# this service for exactly one inbound HTTP request - which is what a user
# quotes back to an operator when a single call failed.
_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
# AG-T025: correlation_id identifies one gateway-observed event end to end;
# session_id/action_id are coarser/finer-grained siblings assigned by the
# same envelope (a session spans many correlation ids - e.g. one chat
# session's worth of prompts; an action id scopes a single tool
# call/execution inside one correlation id) - see
# `gateway/app/schemas/envelope.py::GatewayEnvelope` for where all three
# originate, and `tests/integration/test_gateway_trace_propagation.py` for
# the fixture proving all three (plus organization_id and the OTel trace_id)
# survive unchanged across gateway -> API -> worker -> evidence.
_session_id: ContextVar[str | None] = ContextVar("session_id", default=None)
_action_id: ContextVar[str | None] = ContextVar("action_id", default=None)


def new_correlation_id() -> str:
    return uuid.uuid4().hex


def bind_correlation_id(correlation_id: str) -> None:
    _correlation_id.set(correlation_id)


def current_correlation_id() -> str | None:
    return _correlation_id.get()


def new_request_id() -> str:
    return str(uuid.uuid4())


def bind_request_id(request_id: str) -> None:
    _request_id.set(request_id)


def current_request_id() -> str | None:
    return _request_id.get()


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
    """Injects the current correlation id and active span's trace/span id
    into every log record, defaulting to '-' when none is bound - callers
    never need to remember to pass `extra=` for these three fields."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = current_correlation_id() or "-"
        record.request_id = current_request_id() or "-"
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
    """The span active in the ambient OpenTelemetry context, if any. This
    reads the same context-propagation mechanism `start_as_current_span`
    writes to, regardless of which `TracerProvider` produced the span - so
    it works for logging even though we never register a global provider."""
    from opentelemetry import trace as _trace

    span = _trace.get_current_span()
    return span if span is not None and span.get_span_context().is_valid else None


def configure_logging(service_name: str, level: str = "INFO") -> None:
    """Point the root logger at a single JSON handler. Replaces (rather than
    appends to) any existing handlers, so calling this more than once in a
    process stays idempotent instead of duplicating log lines - it is meant
    to run once at process startup, the same way `settings = Settings()`
    validates once at import time."""
    # `pythonjsonlogger.json` is the current (v3+) formatter location;
    # `pythonjsonlogger.jsonlogger` is the same class kept as a deprecated
    # alias in v3 for v2 compatibility. Import whichever is available so this
    # module works across the `python-json-logger>=2,<4` range pinned in
    # requirements.txt without a deprecation warning on the version CI
    # actually installs.
    try:
        from pythonjsonlogger.json import JsonFormatter
    except ImportError:  # pragma: no cover - exercised only on python-json-logger 2.x
        from pythonjsonlogger.jsonlogger import JsonFormatter

    handler = logging.StreamHandler()
    formatter = JsonFormatter(
        "%(asctime)s %(levelname)s %(name)s %(service)s %(correlation_id)s %(request_id)s "
        "%(session_id)s %(action_id)s %(trace_id)s %(span_id)s %(message)s",
        rename_fields={"levelname": "level", "asctime": "timestamp"},
    )
    handler.setFormatter(formatter)
    handler.addFilter(_ContextFilter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)

    # `service` is constant per process, so bake it into a LoggerAdapter-free
    # filter rather than requiring every call site to pass `extra=`.
    def _add_service(record: logging.LogRecord) -> bool:
        record.service = service_name
        return True

    handler.addFilter(_add_service)


def build_span_exporter(otlp_endpoint: str | None) -> SpanExporter:
    """Pick the span exporter for this process.

    With `OTEL_EXPORTER_OTLP_ENDPOINT` set (spec Appendix A.1), spans go to a
    real collector over OTLP/HTTP and are batched, because a per-span
    synchronous HTTP POST would add network latency to every request. With it
    unset - the local/dev default - `ConsoleSpanExporter` keeps spans visible
    on stdout so nothing is silently dropped.
    """
    if not otlp_endpoint:
        return ConsoleSpanExporter()
    # Imported lazily: the OTLP exporter package is only needed by a
    # deployment that actually configures a collector, so a process that
    # never exports anything does not pay for it at import time.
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
    """Build a `TracerProvider` for `service_name`. Callers hold onto the
    returned provider (see module docstring for why this never touches the
    OpenTelemetry global registry).

    An explicit `exporter` always wins - that is the seam every test uses to
    attach an in-memory exporter.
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
    """Write the currently-active span's context into `carrier` (e.g. a job's
    kwargs dict) as a W3C `traceparent` entry, so a worker that later reads
    `carrier` can continue the same trace. Must be called while a span is
    current (i.e. inside a `with tracer.start_as_current_span(...):` block)."""
    _propagator.inject(carrier)
    return carrier


def extract_trace_context(carrier: Mapping[str, str]) -> otel_context.Context:
    """Read a `traceparent` previously written by `inject_trace_context` and
    return a `Context` the reader can activate via
    `tracer.start_as_current_span(name, context=extract_trace_context(carrier))`
    to start a *child* span of the original one - same `trace_id`, new
    `span_id`, parented to the span that called `inject_trace_context`."""
    return _propagator.extract(carrier)


class ObservabilityMiddleware:
    """ASGI middleware: assigns/propagates a correlation id, wraps every HTTP
    request in a span, records Prometheus request metrics, and logs one
    structured line per completed request.

    Implemented as plain ASGI (not `BaseHTTPMiddleware`) so streaming
    responses are not buffered - relevant later for AG-T028's chunked
    interception, even though today's routes are all non-streaming.
    """

    def __init__(self, app: ASGIApp, *, tracer: Tracer, service_name: str) -> None:
        self._app = app
        self._tracer = tracer
        self._service_name = service_name

    async def __call__(self, scope: Any, receive: Callable[[], Awaitable[Any]], send: Any) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        request = Request(scope)
        correlation_id = request.headers.get("x-correlation-id") or new_correlation_id()
        bind_correlation_id(correlation_id)
        # Always server-assigned - a caller cannot choose its own request id
        # (unlike the correlation id it may legitimately carry in from the
        # gateway), so one client cannot make its errors indistinguishable
        # from another's in the operator's logs.
        request_id = new_request_id()
        bind_request_id(request_id)

        start = time.perf_counter()
        status_holder: dict[str, int] = {"status": 500}
        trace_id_holder = {"trace_id": "-"}

        async def send_wrapper(message: Any) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-correlation-id", correlation_id.encode()))
                headers.append((b"x-request-id", request_id.encode()))
                headers.append((b"x-trace-id", trace_id_holder["trace_id"].encode()))
                message = {**message, "headers": headers}
            await send(message)

        span_name = f"{request.method} {request.url.path}"
        with self._tracer.start_as_current_span(span_name) as span:
            span.set_attribute("http.method", request.method)
            span.set_attribute("http.route", request.url.path)
            span.set_attribute("correlation_id", correlation_id)
            span.set_attribute("request_id", request_id)
            span_context = span.get_span_context()
            trace_id_holder["trace_id"] = format(span_context.trace_id, "032x")
            try:
                await self._app(scope, receive, send_wrapper)
            finally:
                status = status_holder["status"]
                span.set_attribute("http.status_code", status)
                duration = time.perf_counter() - start
                record_http_request(
                    self._service_name, request.method, request.url.path, status, duration
                )
                logging.getLogger("agentguard.request").info(
                    "request completed",
                    extra={
                        "http_method": request.method,
                        "http_path": request.url.path,
                        "http_status": status,
                        "duration_ms": round(duration * 1000, 2),
                    },
                )


def build_response_headers(
    correlation_id: str, trace_id: str, request_id: str | None = None
) -> dict[str, str]:
    """Small helper kept separate from the middleware purely so a unit test
    can assert the header names/values without spinning up an ASGI app."""
    headers = {"x-correlation-id": correlation_id, "x-trace-id": trace_id}
    if request_id is not None:
        headers["x-request-id"] = request_id
    return headers


__all__ = [
    "SERVICE_NAME",
    "ObservabilityMiddleware",
    "bind_action_id",
    "bind_correlation_id",
    "bind_organization_id",
    "bind_request_id",
    "bind_session_id",
    "build_response_headers",
    "configure_logging",
    "configure_tracing",
    "current_action_id",
    "current_correlation_id",
    "current_organization_id",
    "current_request_id",
    "current_session_id",
    "extract_trace_context",
    "inject_trace_context",
    "new_correlation_id",
    "new_request_id",
    "trace_current_span",
]
