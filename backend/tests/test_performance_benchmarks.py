"""AG-T087 evidence: event throughput, dashboard API, and worker-queue
performance benchmarks - all against real, locally running services
(Postgres 16 as a native process, a real `redis-server` process), not
Docker (image pulls are blocked by this sandbox's egress proxy allowlist,
the same constraint documented in AG-T084's evidence) and not mocks.
Gateway decision-path overhead is benchmarked separately in
`gateway/tests/test_proxy_performance_benchmark.py` - that file's own
docstring explains why (the gateway and backend packages both use the
top-level module name `app`, so they cannot be imported in one process).

This file lives under `backend/tests/` (not `tests/integration/`) so it can
reuse `backend/tests/conftest.py`'s `issue_token` and `redis_client`
fixtures; it builds its own real-Postgres fixture inline, the same
`CREATE DATABASE` + `alembic upgrade head` + `DROP DATABASE` pattern
`tests/integration/test_organization_isolation_postgres.py` uses.
"""

from __future__ import annotations

import os
import statistics
import time
import uuid
from collections.abc import Callable, Generator
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest
import redis as redis_lib
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

from app.core.cache import OrganizationQueue  # noqa: E402
from app.core.db import get_db  # noqa: E402
from app.core.org_scope import OrganizationContext, OrganizationScope  # noqa: E402
from app.domain.investigation.enums import (  # noqa: E402
    FindingCategory,
    FindingSeverity,
    FindingStatus,
    IncidentStatus,
)
from app.domain.investigation.models import Finding, Incident  # noqa: E402
from app.main import app  # noqa: E402
from app.repositories.investigation_repository import (  # noqa: E402
    FindingRepository,
    IncidentRepository,
)
from app.services.investigation_service import get_dashboard_summary  # noqa: E402

_MAINT_URL = os.environ.get(
    "AGENTGUARD_TEST_POSTGRES_URL",
    "postgresql+psycopg://agentguard:agentguard@localhost:5432/agentguard",
)


def _psycopg_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://")


def _postgres_reachable() -> bool:
    try:
        with psycopg.connect(_psycopg_dsn(_MAINT_URL), connect_timeout=2):
            return True
    except psycopg.OperationalError:
        return False


def _percentile(samples: list[float], pct: float) -> float:
    ordered = sorted(samples)
    index = min(len(ordered) - 1, int(len(ordered) * pct))
    return ordered[index]


def _report(label: str, samples: list[float], unit: str = "ms") -> None:
    samples = sorted(samples)
    print(
        f"\n[AG-T087] {label} (n={len(samples)}): "
        f"mean={statistics.mean(samples):.4f}{unit} "
        f"median={statistics.median(samples):.4f}{unit} "
        f"p95={_percentile(samples, 0.95):.4f}{unit} "
        f"p99={_percentile(samples, 0.99):.4f}{unit} "
        f"max={max(samples):.4f}{unit}"
    )


@pytest.fixture
def benchmark_db_url() -> Generator[str, None, None]:
    if not _postgres_reachable():
        pytest.skip(
            f"no Postgres reachable at {_MAINT_URL} - run `docker compose up -d postgres` "
            "or set AGENTGUARD_TEST_POSTGRES_URL to point at one (its role needs CREATEDB)"
        )
    db_name = f"agentguard_perf_{uuid.uuid4().hex[:12]}"
    maint_dsn = _psycopg_dsn(_MAINT_URL)

    with psycopg.connect(maint_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{db_name}"')  # noqa: S608 - not user input

    base = _MAINT_URL.rsplit("/", 1)[0]
    db_url = f"{base}/{db_name}"
    try:
        cfg = Config(str(ALEMBIC_INI))
        cfg.set_main_option("sqlalchemy.url", db_url)
        # `script_location = database/migrations` in alembic.ini is relative
        # to the process's cwd, not to alembic.ini's own location - fine
        # when pytest runs from the repo root (as `tests/integration/`
        # does), but this file lives under `backend/tests/`, whose own
        # `backend/pytest.ini` is typically run with cwd=`backend/`. Pin it
        # absolutely so this fixture works regardless of invocation cwd.
        cfg.set_main_option("script_location", str(REPO_ROOT / "database" / "migrations"))
        command.upgrade(cfg, "head")
        yield db_url
    finally:
        with psycopg.connect(maint_dsn, autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (db_name,),
            )
            conn.execute(f'DROP DATABASE IF EXISTS "{db_name}"')  # noqa: S608 - not user input


_CATEGORIES = list(FindingCategory)
_SEVERITIES = list(FindingSeverity)


def _seed_dashboard_data(
    session: Session, scope: OrganizationScope, *, findings: int, incidents: int
) -> None:
    finding_repo = FindingRepository(session, scope)
    for i in range(findings):
        finding_repo.add(
            Finding(
                category=_CATEGORIES[i % len(_CATEGORIES)].value,
                severity=_SEVERITIES[i % len(_SEVERITIES)].value,
                confidence=0.75,
                status=FindingStatus.OPEN.value,
                title=f"Benchmark finding {i}",
                summary="synthetic finding seeded for AG-T087 throughput measurement",
                rule_version="1",
                dedup_key=f"bench-dedup-{uuid.uuid4()}",
            )
        )
    incident_repo = IncidentRepository(session, scope)
    for i in range(incidents):
        incident_repo.add(
            Incident(
                session_id=uuid.uuid4(),
                status=IncidentStatus.OPEN.value,
                severity=_SEVERITIES[i % len(_SEVERITIES)].value,
                finding_ids=[],
            )
        )
    session.commit()


def test_dashboard_summary_query_latency_benchmark(benchmark_db_url: str) -> None:
    """Benchmarks `investigation_service.get_dashboard_summary` directly -
    the real multi-repository aggregate (findings, incidents, MCP trust
    state, pending approvals, coverage) the dashboard API endpoint calls -
    against a realistically populated real Postgres database, isolating
    the DB-bound cost from HTTP/auth overhead (measured separately below).
    """
    org_id = uuid.uuid4()
    scope = OrganizationScope(OrganizationContext(org_id))
    engine = create_engine(benchmark_db_url)
    try:
        with Session(engine) as seed_session:
            _seed_dashboard_data(seed_session, scope, findings=500, incidents=100)

        samples: list[float] = []
        for _ in range(50):
            with Session(engine) as session:
                start = time.perf_counter()
                summary = get_dashboard_summary(session, scope)
                samples.append((time.perf_counter() - start) * 1000)
        assert summary.total_findings == 500
        assert summary.total_incidents == 100

        _report("dashboard_summary (500 findings, 100 incidents, real Postgres)", samples)
        # Regression guard, not a tight SLA: a multi-query aggregate over a
        # few hundred rows on local Postgres should not average a full
        # second - if it does, something is doing unindexed table scans.
        assert statistics.mean(samples) < 1000.0
    finally:
        engine.dispose()


def test_dashboard_api_http_latency_benchmark(
    benchmark_db_url: str, issue_token: Callable[..., str]
) -> None:
    """The same seeded data, but through the real `GET /api/v1/investigation
    /dashboard` HTTP endpoint - adds auth-token verification, FastAPI
    dependency resolution, and Pydantic response serialization on top of
    the raw query-latency number above."""
    org_id = uuid.uuid4()
    scope = OrganizationScope(OrganizationContext(org_id))
    engine = create_engine(benchmark_db_url)
    try:
        with Session(engine) as seed_session:
            _seed_dashboard_data(seed_session, scope, findings=500, incidents=100)

        def _get_db_override() -> Generator[Session, None, None]:
            session = Session(engine)
            try:
                yield session
            finally:
                session.close()

        app.dependency_overrides[get_db] = _get_db_override
        try:
            client = TestClient(app)
            token = issue_token(roles=["viewer"], organization_id=str(org_id))
            headers = {"Authorization": f"Bearer {token}"}

            samples: list[float] = []
            for _ in range(50):
                start = time.perf_counter()
                response = client.get("/api/v1/investigation/dashboard", headers=headers)
                samples.append((time.perf_counter() - start) * 1000)
                assert response.status_code == 200
            assert response.json()["total_findings"] == 500

            _report("GET /api/v1/investigation/dashboard (real Postgres, real HTTP)", samples)
            assert statistics.mean(samples) < 1500.0
        finally:
            app.dependency_overrides.pop(get_db, None)
    finally:
        engine.dispose()


def test_gateway_event_throughput_benchmark(benchmark_db_url: str) -> None:
    """Real event throughput: `record_gateway_event` (the outbox-pattern
    write path every gateway proxy call feeds - AG-T028) followed by
    `process_outbox_batch` (the worker-side claim+publish path - AG-T029),
    both against real Postgres, measuring events/second for each phase
    separately since a real deployment would run them on different
    cadences (synchronous write path vs. async worker poll)."""
    from app.services.gateway_events_service import process_outbox_batch, record_gateway_event

    org_id = uuid.uuid4()
    scope = OrganizationScope(OrganizationContext(org_id))
    engine = create_engine(benchmark_db_url)
    _EVENT_COUNT = 500
    try:
        with Session(engine) as session:
            write_start = time.perf_counter()
            for i in range(_EVENT_COUNT):
                record_gateway_event(
                    session,
                    scope,
                    correlation_id=f"bench-corr-{i}",
                    session_id="bench-session",
                    action_id=f"bench-action-{i}",
                    event_type="prompt",
                    payload={"text": f"benchmark event {i}"},
                )
            session.commit()
            write_elapsed = time.perf_counter() - write_start

        write_throughput = _EVENT_COUNT / write_elapsed
        print(
            f"\n[AG-T087] record_gateway_event write throughput (real Postgres): "
            f"{_EVENT_COUNT} events in {write_elapsed:.4f}s = {write_throughput:.1f} events/sec"
        )

        published: list[uuid.UUID] = []

        def _publisher(record: object, _entry: object) -> None:
            published.append(record.id)  # type: ignore[attr-defined]

        with Session(engine) as session:
            publish_start = time.perf_counter()
            remaining = _EVENT_COUNT
            while remaining > 0:
                batch = process_outbox_batch(
                    session,
                    scope,
                    batch_size=100,
                    publisher=_publisher,
                    now=datetime.now(UTC),
                )
                session.commit()
                if not batch:
                    break
                remaining -= len(batch)
            publish_elapsed = time.perf_counter() - publish_start

        publish_throughput = len(published) / publish_elapsed if publish_elapsed > 0 else 0.0
        print(
            f"[AG-T087] process_outbox_batch claim+publish throughput (real Postgres): "
            f"{len(published)} events in {publish_elapsed:.4f}s = "
            f"{publish_throughput:.1f} events/sec"
        )

        assert len(published) == _EVENT_COUNT
        # Regression guard: local Postgres should comfortably clear tens of
        # events/sec for both phases; a collapse to single digits would
        # indicate a real regression (e.g. a missing index, N+1 query).
        assert write_throughput > 10.0
        assert publish_throughput > 10.0
    finally:
        engine.dispose()


def test_worker_queue_throughput_benchmark(redis_client: redis_lib.Redis) -> None:
    """Real Redis throughput for `OrganizationQueue` (the lightweight
    coordination primitive backing worker-queue-shaped operations today,
    per its own docstring - real background jobs run through Arq per
    ADR-0005, not through this queue) - push then pop, against a real
    `redis-server` process, not a mock of the Redis protocol."""
    queue = OrganizationQueue(redis_client, OrganizationScope(OrganizationContext(uuid.uuid4())))
    _ITEM_COUNT = 2000

    push_start = time.perf_counter()
    for i in range(_ITEM_COUNT):
        queue.push("bench-queue", value=f"item-{i}")
    push_elapsed = time.perf_counter() - push_start
    push_throughput = _ITEM_COUNT / push_elapsed

    assert queue.length("bench-queue") == _ITEM_COUNT

    pop_start = time.perf_counter()
    popped = 0
    while queue.pop("bench-queue") is not None:
        popped += 1
    pop_elapsed = time.perf_counter() - pop_start
    pop_throughput = popped / pop_elapsed if pop_elapsed > 0 else 0.0

    print(
        f"\n[AG-T087] OrganizationQueue push throughput (real redis-server): "
        f"{_ITEM_COUNT} items in {push_elapsed:.4f}s = {push_throughput:.1f} ops/sec"
    )
    print(
        f"[AG-T087] OrganizationQueue pop throughput (real redis-server): "
        f"{popped} items in {pop_elapsed:.4f}s = {pop_throughput:.1f} ops/sec"
    )

    assert popped == _ITEM_COUNT
    assert push_throughput > 100.0
    assert pop_throughput > 100.0
