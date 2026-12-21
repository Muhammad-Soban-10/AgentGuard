"""Prometheus metrics for the worker service (AG-T010).

Mirrors `backend/app/core/metrics.py`'s "module-level singletons on a
private registry" shape, with job/heartbeat metrics instead of HTTP ones -
workers has no inbound HTTP requests to count. A real `/metrics` HTTP
endpoint for scraping is future work (e.g. `prometheus_client.
start_http_server` in `run_forever`); `metrics_payload()` already renders
the standard exposition format so wiring that in later is a one-line change.
"""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, generate_latest

REGISTRY = CollectorRegistry()

WORKER_JOBS_PROCESSED_TOTAL = Counter(
    "agentguard_worker_jobs_processed_total",
    "Total worker jobs processed, labeled by job type and outcome status.",
    ["job_type", "status"],
    registry=REGISTRY,
)

WORKER_HEARTBEAT_TIMESTAMP_SECONDS = Gauge(
    "agentguard_worker_heartbeat_timestamp_seconds",
    "Unix timestamp of the worker's last successful heartbeat.",
    registry=REGISTRY,
)


def record_job_processed(job_type: str, status: str) -> None:
    WORKER_JOBS_PROCESSED_TOTAL.labels(job_type=job_type, status=status).inc()


def record_heartbeat(timestamp_seconds: float) -> None:
    WORKER_HEARTBEAT_TIMESTAMP_SECONDS.set(timestamp_seconds)


def metrics_payload() -> bytes:
    return generate_latest(REGISTRY)


__all__ = [
    "REGISTRY",
    "WORKER_HEARTBEAT_TIMESTAMP_SECONDS",
    "WORKER_JOBS_PROCESSED_TOTAL",
    "metrics_payload",
    "record_heartbeat",
    "record_job_processed",
]
