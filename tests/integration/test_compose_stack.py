"""Contract tests for the Compose stack (spec §11.4, AG-T003).

> "One-command local startup using Docker Compose with safe demo
>  configuration." (§11.4)
> "Database migration job and rollback/forward recovery procedure." (§11.4)

These parse `docker-compose.yml` rather than starting it, so they run
everywhere - including in CI jobs without a Docker daemon - and catch the
class of bug that prompted them.

**The bug they exist for.** Every container started healthily and `docker
compose up --build` looked like a success, but nothing ever created the
database schema: there was no migration step anywhere in the stack, and the
API image contains only `app/` (no `alembic.ini`, no `database/migrations`),
so it could not have run one itself. A clean clone came up with an empty
database and every database-backed endpoint failed on a missing table.
"All containers started" is not the same claim as "the stack works", and
only the second one is worth making.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO_ROOT / "docker-compose.yml"


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    document: dict[str, Any] = yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))
    return document


@pytest.fixture(scope="module")
def services(compose: dict[str, Any]) -> dict[str, Any]:
    return compose["services"]


def test_every_service_the_specification_names_is_present(services: dict[str, Any]) -> None:
    """§11.4's one-command startup covers "web, API, gateway, worker,
    PostgreSQL, Redis, MinIO and OIDC"."""
    for name in (
        "frontend",
        "api",
        "gateway",
        "worker",
        "postgres",
        "redis",
        "minio",
        "keycloak",
    ):
        assert name in services, f"docker-compose.yml is missing the {name!r} service"


def test_a_migration_job_exists_and_runs_alembic(services: dict[str, Any]) -> None:
    assert "migrate" in services, (
        "docker-compose.yml has no migration job, so `docker compose up` would "
        "start the API against an empty database"
    )
    entrypoint = services["migrate"].get("entrypoint")
    assert entrypoint is not None, "the migrate service must declare an explicit entrypoint"
    joined = " ".join(entrypoint) if isinstance(entrypoint, list) else str(entrypoint)
    assert "alembic" in joined and "upgrade" in joined and "head" in joined, (
        f"the migrate service must run `alembic upgrade head`, not {joined!r}"
    )


def test_the_migration_job_can_actually_see_the_migrations(services: dict[str, Any]) -> None:
    """The API image copies only `app/`. Without these mounts the alembic
    binary is present but has no config and no revision scripts to run."""
    mounts = services["migrate"].get("volumes", [])
    joined = " ".join(str(mount) for mount in mounts)
    assert "alembic.ini" in joined, "the migrate service must mount alembic.ini"
    assert "/database" in joined, "the migrate service must mount the database/ directory"
    assert services["migrate"].get("working_dir") == "/app", (
        "alembic.ini's `prepend_sys_path = .` resolves against the working "
        "directory, so it must be /app for the `app` package to be importable"
    )


def test_the_api_waits_for_migrations_to_complete(services: dict[str, Any]) -> None:
    """`depends_on: migrate` alone is not enough - without
    `service_completed_successfully` the API starts as soon as the migration
    *container* starts, which is the race this guards against."""
    depends_on = services["api"].get("depends_on", {})
    assert "migrate" in depends_on, "the api service must wait for migrations"
    assert depends_on["migrate"]["condition"] == "service_completed_successfully", (
        "the api must wait for the migration job to finish, not merely to start"
    )


def test_stateful_dependencies_are_waited_on_by_health_not_by_start(
    services: dict[str, Any],
) -> None:
    for service, dependency in (("migrate", "postgres"), ("api", "postgres"), ("api", "redis")):
        condition = services[service]["depends_on"][dependency]["condition"]
        assert condition == "service_healthy", (
            f"{service} waits on {dependency} with {condition!r}; a container that has "
            "started is not necessarily one that can accept connections"
        )


def test_the_seed_job_is_opt_in(services: dict[str, Any]) -> None:
    """Seeding writes demonstration data. It must never happen implicitly as
    part of bringing the stack up."""
    assert "seed" in services
    assert "seed" in services["seed"].get("profiles", []), (
        "the seed job must sit behind a profile so `docker compose up` skips it"
    )


def test_no_service_ships_a_real_looking_secret(services: dict[str, Any]) -> None:
    """§11.4 requires "safe demo configuration". Every credential in the
    committed stack is a visibly-placeholder value, and `Settings` refuses to
    start with one outside development."""
    placeholder_markers = ("change-me", "agentguard", "local-admin", "demo-change-me")
    for name, service in services.items():
        for key, value in (service.get("environment") or {}).items():
            if not isinstance(value, str):
                continue
            if any(token in key.upper() for token in ("PASSWORD", "SECRET", "KEY")):
                assert any(marker in value for marker in placeholder_markers), (
                    f"{name}.{key} does not look like a placeholder credential"
                )


def test_the_trace_collector_is_wired_to_the_configured_endpoint(
    services: dict[str, Any],
) -> None:
    assert "otel-collector" in services
    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318" in env_example, (
        "the collector service and the configured endpoint must agree, or traces "
        "silently go nowhere"
    )
