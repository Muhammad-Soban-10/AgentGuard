"""AG-T010 evidence: structured logging, tracing and correlation-id
propagation for the backend API service.

Uses the real OpenTelemetry SDK (`TracerProvider` + `InMemorySpanExporter`)
rather than a stand-in for spans, and a real `logging` pipeline with the
real `python-json-logger` formatter for log lines - only the *exporter*
destination (in-memory instead of stdout/a collector) is swapped for
tests, matching the pattern used for Redis/S3 in AG-T009 (real client,
throwaway/local backend).
"""

from __future__ import annotations

import json
import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core.observability import (
    ObservabilityMiddleware,
    bind_correlation_id,
    configure_logging,
    configure_tracing,
    current_correlation_id,
    extract_trace_context,
    inject_trace_context,
    new_correlation_id,
)


def test_new_correlation_id_generates_distinct_values() -> None:
    assert new_correlation_id() != new_correlation_id()


def test_bind_and_current_correlation_id_round_trip() -> None:
    bind_correlation_id("corr-abc")
    assert current_correlation_id() == "corr-abc"


def test_configure_tracing_produces_spans_on_the_given_exporter() -> None:
    exporter = InMemorySpanExporter()
    provider = configure_tracing("test-service", exporter=exporter)
    tracer = provider.get_tracer("test")

    with tracer.start_as_current_span("unit.span"):
        pass

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].name == "unit.span"
    assert spans[0].resource.attributes["service.name"] == "test-service"


def test_inject_then_extract_trace_context_yields_a_child_of_the_same_trace() -> None:
    exporter = InMemorySpanExporter()
    provider = configure_tracing("test-service", exporter=exporter)
    tracer = provider.get_tracer("test")

    carrier: dict[str, str] = {}
    with tracer.start_as_current_span("parent.span") as parent_span:
        inject_trace_context(carrier)
        parent_trace_id = parent_span.get_span_context().trace_id
        parent_span_id = parent_span.get_span_context().span_id

    assert "traceparent" in carrier

    extracted_context = extract_trace_context(carrier)
    with tracer.start_as_current_span("child.span", context=extracted_context) as child_span:
        child_trace_id = child_span.get_span_context().trace_id

    assert child_trace_id == parent_trace_id

    spans = {s.name: s for s in exporter.get_finished_spans()}
    assert spans["child.span"].parent is not None
    assert spans["child.span"].parent.span_id == parent_span_id


def test_extract_of_an_empty_carrier_starts_a_fresh_trace() -> None:
    exporter = InMemorySpanExporter()
    provider = configure_tracing("test-service", exporter=exporter)
    tracer = provider.get_tracer("test")

    with tracer.start_as_current_span("standalone.span", context=extract_trace_context({})) as span:
        assert span.get_span_context().is_valid


def test_observability_middleware_stamps_correlation_and_trace_headers() -> None:
    exporter = InMemorySpanExporter()
    provider = configure_tracing("test-service", exporter=exporter)
    tracer = provider.get_tracer("test")

    app = FastAPI()
    app.add_middleware(ObservabilityMiddleware, tracer=tracer, service_name="test-service")

    @app.get("/ping")
    async def ping() -> dict[str, str]:
        return {"ok": "true"}

    client = TestClient(app)
    response = client.get("/ping")

    assert response.status_code == 200
    assert response.headers["x-correlation-id"]
    assert len(response.headers["x-trace-id"]) == 32

    spans = exporter.get_finished_spans()
    assert any(s.name == "GET /ping" for s in spans)
    matching = next(s for s in spans if s.name == "GET /ping")
    assert matching.attributes is not None
    assert matching.attributes["http.status_code"] == 200


def test_observability_middleware_honours_an_inbound_correlation_id() -> None:
    exporter = InMemorySpanExporter()
    provider = configure_tracing("test-service", exporter=exporter)
    tracer = provider.get_tracer("test")

    app = FastAPI()
    app.add_middleware(ObservabilityMiddleware, tracer=tracer, service_name="test-service")

    @app.get("/ping")
    async def ping() -> dict[str, str]:
        return {"ok": "true"}

    client = TestClient(app)
    response = client.get("/ping", headers={"x-correlation-id": "caller-supplied-id"})

    assert response.headers["x-correlation-id"] == "caller-supplied-id"


def test_configure_logging_emits_single_line_json_with_context_fields(capsys) -> None:  # type: ignore[no-untyped-def]
    configure_logging("test-service", level="INFO")
    bind_correlation_id("corr-log-test")

    logging.getLogger("test.logger").info("hello world")

    captured = capsys.readouterr()
    lines = [line for line in captured.err.splitlines() if line.strip()]
    assert len(lines) == 1

    payload = json.loads(lines[0])
    assert payload["message"] == "hello world"
    assert payload["service"] == "test-service"
    assert payload["correlation_id"] == "corr-log-test"
    assert payload["trace_id"] == "-"
    assert payload["level"] == "INFO"
