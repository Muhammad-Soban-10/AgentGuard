"""AG-T100 evidence: "Final acceptance and sign-off - Run acceptance
checklist from clean environment and record coordinator/team sign-off."
Required evidence: "Signed checklist and final release artifacts."

This is the automated half of the final acceptance checklist
(`docs/handover/ACCEPTANCE_CHECKLIST.md` is the human-readable document
this test's own real output feeds into): stood up against a genuinely
fresh, throwaway, freshly-migrated PostgreSQL 16 database - not a reused
one, not SQLite - it proves, in one real run, that a brand-new environment
can be migrated to head, seeded with one of every governed entity type
(AG-T093), and pass its own assurance suite (AG-T077) end to end, then
exports a real OpenAPI document from the actual running app. Nothing here
is a second, weaker copy of an existing test - it deliberately drives the
same real functions AG-T093/AG-T077/AG-T078 already cover, one more time,
against one single fresh environment, in the specific "is this environment
ready to accept" order an operator standing up a new deployment would
actually run them in.

Recording a "coordinator/team sign-off" is explicitly the project
operator's own act, not something this test (or any agent-run code) can
honestly perform on their behalf - the same posture this project has held
for AG-T001's own architecture-ADR approval throughout. This file proves
every checklist item that *can* be proven by running real code; the
checklist document's own sign-off section is left for the operator to
complete and date after reviewing this evidence.
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Generator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
SCRIPTS_ROOT = REPO_ROOT / "scripts"
sys.path.insert(0, str(BACKEND_ROOT))
sys.path.insert(0, str(SCRIPTS_ROOT))
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

import os  # noqa: E402

import seed_acceptance_environment as seed_module  # noqa: E402

from app.core.org_scope import OrganizationContext, OrganizationScope  # noqa: E402
from app.main import app as backend_app  # noqa: E402
from app.services.investigation_service import (  # noqa: E402
    compute_current_coverage,
    run_assurance_suite,
)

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


def _create_empty_db(maint_dsn: str, db_name: str) -> None:
    with psycopg.connect(maint_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{db_name}"')  # noqa: S608 - not user input


def _drop_db(maint_dsn: str, db_name: str) -> None:
    with psycopg.connect(maint_dsn, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid()",
            (db_name,),
        )
        conn.execute(f'DROP DATABASE IF EXISTS "{db_name}"')  # noqa: S608 - not user input


@pytest.fixture
def clean_environment_db_url() -> Generator[str, None, None]:
    """A brand-new database this test alone owns, migrated to head from
    nothing - the "clean environment" this task's own wording names, not a
    database any other test or fixture has ever touched."""
    if not _postgres_reachable():
        pytest.skip(f"no Postgres reachable at {_MAINT_URL}")
    db_name = f"agentguard_final_acceptance_{uuid.uuid4().hex[:12]}"
    maint_dsn = _psycopg_dsn(_MAINT_URL)
    _create_empty_db(maint_dsn, db_name)
    base = _MAINT_URL.rsplit("/", 1)[0]
    db_url = f"{base}/{db_name}"
    try:
        cfg = Config(str(ALEMBIC_INI))
        cfg.set_main_option("sqlalchemy.url", db_url)
        cfg.set_main_option("script_location", str(REPO_ROOT / "database" / "migrations"))
        command.upgrade(cfg, "head")
        yield db_url
    finally:
        _drop_db(maint_dsn, db_name)


def test_a_clean_environment_migrates_seeds_and_passes_its_own_assurance_suite(
    clean_environment_db_url: str,
) -> None:
    scope = OrganizationScope(OrganizationContext(organization_id=seed_module.DEMO_ORGANIZATION_ID))
    engine = create_engine(clean_environment_db_url)
    try:
        with Session(engine) as session:
            # --- checklist item 1: a clean environment starts out unseeded
            assert seed_module.verify(session, scope) is None
            print(
                "\n[AG-T100] checklist item 1: clean environment reports as not yet seeded - PASS"
            )

            # --- checklist item 2: seeding a clean environment creates one
            # of every governed entity type (AG-T093's own mechanism, run
            # here as this task's own acceptance gate)
            summary = seed_module.seed(session, scope)
            session.commit()
            for key in seed_module.REQUIRED_KEYS:
                assert key in summary and summary[key], f"missing seeded entity: {key}"
            print(f"[AG-T100] checklist item 2: seeded {len(summary)} governed entities - PASS")
            print(f"           seeded entity summary: {summary}")

            # --- checklist item 3: re-verifying the freshly seeded
            # environment reports the same entities back (seed
            # verification, the other half of AG-T093's own evidence)
            verified = seed_module.verify(session, scope)
            assert verified == summary
            print("[AG-T100] checklist item 3: seed verification matches what was seeded - PASS")

            # --- checklist item 4: the platform's own assurance suite
            # (AG-T077) passes every safe-fixture case, on this fresh
            # environment, not a long-lived dev database that could have
            # accumulated stale state
            assurance_run = run_assurance_suite(session, scope)
            session.commit()
            print(
                f"[AG-T100] checklist item 4: assurance suite - "
                f"{assurance_run.passed_cases}/{assurance_run.total_cases} cases passed, "
                f"corpus_versions={assurance_run.corpus_versions}"
            )
            assert assurance_run.failed_cases == 0
            assert assurance_run.total_cases > 0

            # Every configured corpus contributes to this fresh coverage snapshot.
            coverage = compute_current_coverage(session, scope)
            print(
                f"[AG-T100] checklist item 5: control coverage score="
                f"{coverage.overall_score} categories="
                f"{[(c.category.value, c.score, c.reason_codes) for c in coverage.categories]}"
            )
            assert coverage.categories
            for entry in coverage.categories:
                assert entry.score == pytest.approx(1.0), entry
                assert entry.reason_codes == []
            assert coverage.overall_score == pytest.approx(1.0)
    finally:
        engine.dispose()


def test_the_real_openapi_document_generates_cleanly_from_the_running_apps() -> None:
    """Checklist item 6: the release's own API contract (this task's
    "final release artifacts" evidence) is generated directly from the
    real, importable FastAPI app objects - never hand-written - so it
    cannot drift from what the running services actually serve."""
    backend_spec: dict[str, Any] = backend_app.openapi()
    assert backend_spec["info"]["title"] == "AgentGuard API"
    assert len(backend_spec["paths"]) >= 60
    print(
        f"\n[AG-T100] checklist item 6: backend OpenAPI document has "
        f"{len(backend_spec['paths'])} real paths - PASS"
    )
