"""AG-T087 evidence: gateway decision-path performance benchmark.

AG-T034 already benchmarked the in-process proxy pipeline cost
(`scripts/bench_gateway_proxy.py`, writing a live, `run_quality_checks.sh`
-regenerated report to `docs/evidence/AG-T034-gateway-benchmark-report.md`)
- that number is not re-measured here, to avoid two competing "authoritative"
benchmarks for the same code path. What AG-T034 does *not* cover is the
full HTTP round trip real callers actually experience - AG-T034's own
methodology note is explicit that it measures "no network hop." This file
adds exactly that: the real `POST /v1/proxy` endpoint through `TestClient`,
which is FastAPI request routing + client-secret auth + Pydantic body/
response (de)serialization on top of AG-T034's in-process number.

Honesty note (see the architecture field guide and `app/domain/hooks.py`'s
own docstring): there is no real, versioned policy engine wired into the
gateway yet - ADR-0003 (policy engine boundary) is "future work" here, and
`PRE_HOOKS`/`POST_HOOKS` only contain the observe-only placeholder hook.
So neither this benchmark nor AG-T034's measures a real policy engine's
evaluation cost - that number does not exist yet to measure honestly.
Backend's real tool-authorization decision engine (what ADR-0002 says the
gateway should eventually call in-process here) is measured separately in
`backend/tests/test_performance_benchmarks.py`.
"""

from __future__ import annotations

import statistics
import time

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.security.client_auth import CLIENT_ID_HEADER, CLIENT_SECRET_HEADER

_ITERATIONS = 500


def _percentile(samples: list[float], pct: float) -> float:
    ordered = sorted(samples)
    index = min(len(ordered) - 1, int(len(ordered) * pct))
    return ordered[index]


def test_end_to_end_http_proxy_endpoint_overhead_benchmark() -> None:
    """The real `/v1/proxy` HTTP endpoint - AG-T034's in-process number
    plus request parsing, client-secret auth, and JSON response
    serialization, the same way a real caller would experience it."""
    client = TestClient(app)
    dev_client = settings.gateway_clients["agentguard-dev-client"]
    headers = {
        CLIENT_ID_HEADER: "agentguard-dev-client",
        CLIENT_SECRET_HEADER: dev_client.secret,
    }
    body_template: dict[str, object] = {
        "organization_id": str(dev_client.organization_id),
        "correlation_id": "corr-bench-http",
        "session_id": "sess-bench-http",
        "action_id": "act-bench-http",
        "event_type": "prompt",
        "payload": {"text": "what is a good, benign question to ask a model?"},
    }

    samples: list[float] = []
    for _ in range(_ITERATIONS):
        start = time.perf_counter()
        response = client.post("/v1/proxy", json=body_template, headers=headers)
        samples.append((time.perf_counter() - start) * 1000)
        assert response.status_code == 200

    samples.sort()
    print(
        f"\n[AG-T087] end-to-end HTTP /v1/proxy (n={_ITERATIONS}): "
        f"mean={statistics.mean(samples):.4f}ms "
        f"median={statistics.median(samples):.4f}ms "
        f"p95={_percentile(samples, 0.95):.4f}ms "
        f"p99={_percentile(samples, 0.99):.4f}ms "
        f"max={max(samples):.4f}ms"
    )
    assert statistics.median(samples) < 100.0
