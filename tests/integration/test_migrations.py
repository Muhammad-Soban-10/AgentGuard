"""AG-T008 evidence: empty and populated upgrade/downgrade evidence.

Runs the real Alembic revision history (database/migrations/) against a
throwaway SQLite database per test. This is possible without a real
Postgres because the ORM models (backend/app/core/models.py, AG-T005) use
SQLAlchemy's dialect-portable Uuid/JSON types specifically so migrations are
exercisable this way in CI/locally; the real target in dev/prod is Postgres
via DATABASE_URL, unchanged.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

REPO_ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = REPO_ROOT / "alembic.ini"


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(REPO_ROOT / "database" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _insert_organization(db_url: str) -> None:
    now = datetime.now(UTC).isoformat()
    engine = create_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "insert into organizations (id, name, slug, created_at, updated_at) "
                    "values (:id, :name, :slug, :now, :now)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "name": "Populated Org",
                    "slug": "populated-org",
                    "now": now,
                },
            )
    finally:
        engine.dispose()


def _table_names(db_url: str) -> set[str]:
    engine = create_engine(db_url)
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


@pytest.fixture
def db_url(tmp_path: Path) -> str:
    return f"sqlite:///{tmp_path / 'migrations_test.db'}"


def test_upgrade_head_on_an_empty_database_creates_the_expected_tables(db_url: str) -> None:
    command.upgrade(_alembic_config(db_url), "head")

    assert {
        "support_demo_orders",
        "organizations",
        "workspaces",
        # AG-T012-T015: AI Asset/Agent Registry baseline.
        "ai_systems",
        "model_registry_entries",
        "agent_registry_entries",
        "data_source_registry_entries",
        "registry_change_events",
        # AG-T016-T019: memory store, MCP server, tool registries and the
        # relationship graph.
        "memory_store_registry_entries",
        "mcp_server_registry_entries",
        "tool_registry_entries",
        "registry_relationships",
        # AG-T032: gateway event outbox.
        "gateway_event_records",
        "outbox_entries",
        # AG-T041-T042: RAG ingestion provenance and ACL-preserving chunks.
        "rag_provenance_records",
        "rag_context_chunks",
        # AG-T047-T048: agent identity/delegation/session manager baseline.
        "agent_sessions",
        "delegation_grants",
        # AG-T052: MCP tool capability fingerprint history.
        "tool_fingerprint_records",
        # AG-T054: tool risk profiles.
        "tool_risk_profiles",
        # AG-T059: execution tokens.
        "execution_tokens",
        # AG-T061-T064: memory compartments and provenance records.
        "memory_compartments",
        "memory_provenance_records",
        # AG-T065: agent-to-agent message tracing.
        "agent_message_events",
        # AG-T069: action-effect verification audit records.
        "action_effect_records",
        # AG-T070: approval queue and change preview.
        "approval_requests",
        # AG-T071-T072: approval decision audit trail and sandbox/dry-run
        # execution previews.
        "approval_decision_records",
        "sandbox_execution_records",
        # AG-T073-T080: AI Detection/Investigation/Assurance.
        "findings",
        "incidents",
        "investigation_notes",
        "assurance_runs",
        "export_jobs",
        # AG-T081: policy administration.
        "policy_versions",
        # AG-T082: notifications/ticketing.
        "notification_delivery_records",
        "ticket_links",
    }.issubset(_table_names(db_url))


def test_downgrade_base_on_an_empty_database_drops_the_tables(db_url: str) -> None:
    cfg = _alembic_config(db_url)
    command.upgrade(cfg, "head")

    command.downgrade(cfg, "base")

    tables = _table_names(db_url)
    assert "organizations" not in tables
    assert "workspaces" not in tables
    # Alembic's own bookkeeping table is cleared back to empty, not dropped.
    assert "alembic_version" in tables
    engine = create_engine(db_url)
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("select version_num from alembic_version")).fetchall()
    finally:
        engine.dispose()
    assert rows == []


def test_downgrade_on_a_populated_database_succeeds_without_error(db_url: str) -> None:
    """The 'populated' half of AG-T008's evidence: migrations must not assume
    an empty database. Downgrading the baseline revision is necessarily
    destructive (it drops the tables it created), but it must still execute
    cleanly against a table that actually holds a row, not crash."""
    cfg = _alembic_config(db_url)
    command.upgrade(cfg, "head")
    _insert_organization(db_url)

    command.downgrade(cfg, "base")  # must not raise despite existing data

    assert "organizations" not in _table_names(db_url)


def test_upgrade_after_a_populated_downgrade_recreates_a_clean_schema(db_url: str) -> None:
    """Round-trips upgrade -> populate -> downgrade -> upgrade, proving the
    schema comes back identically and isn't corrupted by having carried real
    data through a downgrade."""
    cfg = _alembic_config(db_url)
    command.upgrade(cfg, "head")
    _insert_organization(db_url)

    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")

    assert {"organizations", "workspaces"}.issubset(_table_names(db_url))
    engine = create_engine(db_url)
    try:
        with engine.connect() as conn:
            count = conn.execute(text("select count(*) from organizations")).scalar_one()
    finally:
        engine.dispose()
    assert count == 0  # re-created empty, not resurrected with the old row


def test_upgrade_head_twice_is_idempotent(db_url: str) -> None:
    cfg = _alembic_config(db_url)
    command.upgrade(cfg, "head")

    command.upgrade(cfg, "head")  # must not raise

    assert {"organizations", "workspaces"}.issubset(_table_names(db_url))
