"""Prometheus metrics (AG-T010).

Two metric objects, both created once at import time (Prometheus client's
default `CollectorRegistry` raises `ValueError: Duplicated timeseries` if a
metric with the same name is registered twice, so these must stay
module-level singletons rather than being constructed inside a function).
`/metrics` (wired in `app.main`) serves them in the standard Prometheus text
exposition format via `metrics_payload()`.
"""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)

REGISTRY = CollectorRegistry()

HTTP_REQUESTS_TOTAL = Counter(
    "agentguard_http_requests_total",
    "Total HTTP requests handled, labeled by service/method/path/status.",
    ["service", "method", "path", "status"],
    registry=REGISTRY,
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "agentguard_http_request_duration_seconds",
    "HTTP request duration in seconds, labeled by service/method/path.",
    ["service", "method", "path"],
    registry=REGISTRY,
)


def record_http_request(
    service: str, method: str, path: str, status: int, duration_seconds: float
) -> None:
    HTTP_REQUESTS_TOTAL.labels(service=service, method=method, path=path, status=str(status)).inc()
    HTTP_REQUEST_DURATION_SECONDS.labels(service=service, method=method, path=path).observe(
        duration_seconds
    )


def metrics_payload() -> tuple[bytes, str]:
    """Render the current registry in Prometheus text exposition format."""
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST


__all__ = [
    "HTTP_REQUESTS_TOTAL",
    "HTTP_REQUEST_DURATION_SECONDS",
    "REGISTRY",
    "metrics_payload",
    "record_http_request",
]
