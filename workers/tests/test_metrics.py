"""AG-T010 evidence: Prometheus metrics wiring for the worker service."""

from __future__ import annotations

from metrics import metrics_payload, record_heartbeat, record_job_processed


def test_job_processed_counter_is_reflected_in_the_payload() -> None:
    record_job_processed("fixture", "success")

    text = metrics_payload().decode()

    assert 'agentguard_worker_jobs_processed_total{job_type="fixture",status="success"}' in text


def test_heartbeat_gauge_is_reflected_in_the_payload() -> None:
    record_heartbeat(1_700_000_000.0)

    lines = metrics_payload().decode().splitlines()
    gauge_lines = [
        line for line in lines if line.startswith("agentguard_worker_heartbeat_timestamp_seconds ")
    ]

    assert len(gauge_lines) == 1
    assert float(gauge_lines[0].split()[1]) == 1_700_000_000.0
