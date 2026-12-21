#!/usr/bin/env python3
"""AG-T093: deterministic seed script for the final acceptance environment.

Creates exactly one of each governed entity type this platform tracks - an
AI system, an agent, an agent session, an MCP server, a tool, an ingested
RAG document with its chunks, an active policy version, and a fully
resolved (sandbox-previewed, approved) approval request - all through the
same real service-layer functions (`app.services.*`) the API routers call,
never by hand-crafting rows, so a fresh environment seeded by this script
is indistinguishable from one built up through normal use of the product.

Deterministic and idempotent: every entity is looked up by its natural key
(name, correlation id, policy id, or - for RAG documents -
`ingest_document`'s own built-in `(data_source_id, external_ref)`
idempotency) before being created, so running this script twice against
the same database produces the same eight entities, not sixteen. That is
what this task's "seed verification" evidence requires: not just that a
fresh environment can be seeded once, but that seeding is safe to re-run
(the way a real deploy pipeline would invoke it on every environment
bring-up, not just the first one).

Uses the same fixed demo organization id
(`11111111-1111-4111-8111-111111111111`) already used consistently across
this repository's dev/test fixtures - `backend/tests/conftest.py`,
`deployments/keycloak/agentguard-dev-realm.json`'s dev realm, and
`gateway/app/core/config.py`'s dev client config all agree on it - so a
freshly seeded environment lines up with the dev Keycloak realm's
organization claim and the gateway's dev client without any extra
configuration.

Usage: python scripts/seed_acceptance_environment.py [--verify-only]
  Reads the target database from AGENTGUARD_DB_URL (SQLAlchemy URL),
  defaulting to the same local value docker-compose.yml's postgres service
  uses. Runs Alembic migrations to head before seeding (safe/idempotent on
  an already-migrated database). --verify-only skips seeding and just
  prints what already exists (or exits non-zero if anything is missing) -
  the "seed verification" half of this task's evidence, usable against an
  environment this script (or an equivalent CI/deploy step) already seeded.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND_ROOT))
ALEMBIC_INI = REPO_ROOT / "alembic.ini"

from app.core.org_scope import OrganizationContext, OrganizationScope  # noqa: E402
from app.domain.approval.enums import SandboxExecutionMode  # noqa: E402
from app.domain.investigation.enums import FindingCategory, FindingSeverity  # noqa: E402
from app.domain.registry.enums import (  # noqa: E402
    Environment,
    LifecycleState,
    McpTransport,
    RiskLevel,
    SideEffectClass,
    TrustState,
)
from app.domain.registry.models import (  # noqa: E402
    AgentRegistryEntry,
    AISystem,
    McpServerRegistryEntry,
    ToolRegistryEntry,
)
from app.domain.tool_authorization.enums import TargetClass  # noqa: E402
from app.repositories.agent_sessions_repository import AgentSessionRepository  # noqa: E402
from app.repositories.approval_repository import ApprovalRequestRepository  # noqa: E402
from app.repositories.investigation_repository import FindingRepository  # noqa: E402
from app.repositories.rag_ingestion_repository import ProvenanceRecordRepository  # noqa: E402
from app.services import (  # noqa: E402
    agent_sessions_service,
    approval_service,
    investigation_service,
    policy_admin_service,
    rag_ingestion_service,
    registry_service,
    tool_authorization_service,
)
from app.services.approval_service import ApprovalNotPendingError  # noqa: E402

DEFAULT_DB_URL = "postgresql+psycopg://agentguard:agentguard@localhost:5432/agentguard"

DEMO_ORGANIZATION_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")

AI_SYSTEM_NAME = "AgentGuard Acceptance Assistant"
AGENT_NAME = "acceptance-demo-agent"
MCP_SERVER_NAME = "Acceptance Demo MCP Server"
TOOL_NAME = "send_payment_notification"
DATA_SOURCE_ID = uuid.UUID("22222222-2222-4222-8222-222222222222")
DOCUMENT_EXTERNAL_REF = "ag-t093-acceptance-handbook"
POLICY_ID = "demo-policy"
SEED_SESSION_TASK = "AG-T093 acceptance seed"
SEED_APPROVAL_CORRELATION_ID = "ag-t093-seed-approval-1"

REQUIRED_KEYS = (
    "organization_id",
    "ai_system_id",
    "agent_registry_entry_id",
    "agent_session_id",
    "mcp_server_registry_entry_id",
    "tool_registry_entry_id",
    "rag_provenance_record_id",
    "rag_chunk_count",
    "policy_id",
    "policy_active_version",
    "approval_request_id",
    "approval_status",
)


def _find_by_name(items: Sequence[Any], name: str) -> Any | None:
    return next((item for item in items if item.name == name), None)


def seed(session: Session, scope: OrganizationScope) -> dict[str, object]:
    """Create (or find, if already seeded) exactly one of every governed
    entity type, wired together the way a real deployment's fixtures would
    be: the agent belongs to the AI system, the tool belongs to the MCP
    server, the approval request is for that agent's session invoking that
    tool, and so on - a connected graph, not eight unrelated rows."""

    # 1. AI system
    ai_system = _find_by_name(registry_service.list_ai_systems(session, scope), AI_SYSTEM_NAME)
    if ai_system is None:
        ai_system = registry_service.create_ai_system(
            session,
            scope,
            AISystem(
                name=AI_SYSTEM_NAME,
                purpose=(
                    "AG-T093 seeded acceptance environment - a deterministic, "
                    "end-to-end demo asset covering every governed entity type."
                ),
                environment=Environment.PRODUCTION.value,
                owner="agentguard-acceptance@example.test",
                lifecycle_state=LifecycleState.ACTIVE.value,
                trust_state=TrustState.TRUSTED.value,
            ),
        )

    # 2. Agent registry entry
    agent_entry = _find_by_name(
        registry_service.list_agent_registry_entries(session, scope), AGENT_NAME
    )
    if agent_entry is None:
        agent_entry = registry_service.create_agent_registry_entry(
            session,
            scope,
            AgentRegistryEntry(
                ai_system_id=ai_system.id,
                name=AGENT_NAME,
                framework="langgraph",
                owner="agentguard-acceptance@example.test",
                purpose="Handles seeded acceptance-test tool calls and RAG retrieval.",
                environment=Environment.PRODUCTION.value,
                lifecycle_state=LifecycleState.ACTIVE.value,
            ),
        )

    # 3. Agent session
    session_repo = AgentSessionRepository(session, scope)
    agent_session = next(
        (
            row
            for row in session_repo.list_all()
            if row.agent_id == agent_entry.id and row.task == SEED_SESSION_TASK
        ),
        None,
    )
    if agent_session is None:
        agent_session = agent_sessions_service.create_session(
            session,
            scope,
            agent_id=agent_entry.id,
            subject="acceptance-operator",
            task=SEED_SESSION_TASK,
            purpose="AG-T093 fixture session for the acceptance environment.",
            expires_at=datetime.now(UTC) + timedelta(days=365),
        )

    # 4. MCP server registry entry
    mcp_server = _find_by_name(
        registry_service.list_mcp_server_registry_entries(session, scope), MCP_SERVER_NAME
    )
    if mcp_server is None:
        mcp_server = registry_service.create_mcp_server_registry_entry(
            session,
            scope,
            McpServerRegistryEntry(
                name=MCP_SERVER_NAME,
                endpoint_reference="https://mcp.acceptance.agentguard.test/mcp",
                transport=McpTransport.HTTP.value,
                owner="agentguard-acceptance@example.test",
                trust_state=TrustState.TRUSTED.value,
            ),
        )

    # 5. Tool registry entry
    tool = _find_by_name(registry_service.list_tool_registry_entries(session, scope), TOOL_NAME)
    if tool is None:
        tool = registry_service.create_tool_registry_entry(
            session,
            scope,
            ToolRegistryEntry(
                mcp_server_id=mcp_server.id,
                name=TOOL_NAME,
                schema_digest="a" * 64,
                capability_tags=["payments", "notification"],
                side_effect_class=SideEffectClass.EXTERNAL_EFFECT.value,
                risk_default=RiskLevel.HIGH.value,
            ),
        )

    # 6. RAG document ingestion - `ingest_document` is itself idempotent on
    # (data_source_id, external_ref), so no manual lookup is needed here.
    provenance = rag_ingestion_service.ingest_document(
        session,
        scope,
        data_source_id=DATA_SOURCE_ID,
        external_ref=DOCUMENT_EXTERNAL_REF,
        content=(
            "AgentGuard acceptance handbook. Section 1: escalation contacts for "
            "production incidents. Section 2: on-call rotation and paging policy."
        ),
        owner="agentguard-acceptance@example.test",
        allowed_agents=[str(agent_entry.id)],
    )
    existing_chunks = rag_ingestion_service.list_chunks_for_document(session, scope, provenance.id)
    chunks = existing_chunks or rag_ingestion_service.ingest_chunks(
        session,
        scope,
        provenance_record=provenance,
        chunk_contents=[
            "Section 1: escalation contacts for production incidents.",
            "Section 2: on-call rotation and paging policy.",
        ],
    )

    # 7. Policy version - reuses this repo's own `fixtures/policies/policy_v1.json`
    # as the seeded content, the same "one source of truth" convention
    # AG-T091's Kubernetes manifests already established for configuration.
    active_policy = policy_admin_service.get_active_policy_version(session, scope, POLICY_ID)
    if active_policy is None:
        policy_fixture_path = REPO_ROOT / "fixtures" / "policies" / "policy_v1.json"
        content = json.loads(policy_fixture_path.read_text())
        version = policy_admin_service.import_policy_version(
            session,
            scope,
            policy_id=POLICY_ID,
            content=content,
            source="seed-script",
            created_by="seed-script",
        )
        active_policy = policy_admin_service.activate_policy_version(
            session, scope, policy_id=POLICY_ID, version=version.version
        )

    # 8. Tool risk profile + a fully resolved approval request (sandbox
    # preview, then approval) - `EXTERNAL_EFFECT` + `reversible=True` is
    # the one baseline-table combination that resolves to `PolicyAction.
    # APPROVAL` without depending on classification escalation (see
    # `app.domain.tool_authorization.policy_engine._BASELINE_TABLE`), so
    # this is deterministic across runs regardless of argument content.
    risk_profile = tool_authorization_service.get_risk_profile_for_tool(session, scope, tool.id)
    if risk_profile is None:
        tool_authorization_service.create_risk_profile(
            session,
            scope,
            tool_registry_entry_id=tool.id,
            target_class=TargetClass.FINANCIAL,
            data_classes_accessed=["customer_contact"],
            reversible=True,
            default_obligations=[],
        )

    approval_repo = ApprovalRequestRepository(session, scope)
    approval = next(
        (
            row
            for row in approval_repo.list_all()
            if row.correlation_id == SEED_APPROVAL_CORRELATION_ID
        ),
        None,
    )
    if approval is None:
        outcome = tool_authorization_service.authorize_tool_action(
            session,
            scope,
            correlation_id=SEED_APPROVAL_CORRELATION_ID,
            subject="acceptance-operator",
            agent_id=agent_entry.id,
            session_id=agent_session.id,
            tool_registry_entry_id=tool.id,
            target="https://payments.example.test/notify",
            arguments={"amount_usd": 42, "recipient": "customer-demo-001"},
            side_effect_class=SideEffectClass.EXTERNAL_EFFECT,
        )
        approval = approval_service.create_approval_request(
            session, scope, outcome=outcome, requested_by="acceptance-operator"
        )
        # Sandbox-preview before approving: `record_sandbox_execution`
        # requires a still-PENDING request (see `ApprovalNotPendingError`'s
        # docstring), so this must run before `approve_request`, not after.
        approval_service.record_sandbox_execution(
            session,
            scope,
            approval.id,
            mode=SandboxExecutionMode.SAFE_PREVIEW,
            executed_by="acceptance-operator",
        )
        approval = (
            approval_service.approve_request(
                session, scope, approval.id, approver="acceptance-approver"
            )
            or approval
        )
    elif approval.status == "pending":
        # A previous run created the request but the process died before
        # resolving it (or --verify-only was run against a partial seed) -
        # finish resolving it rather than leaving a dangling PENDING row.
        with contextlib.suppress(ApprovalNotPendingError):
            approval_service.record_sandbox_execution(
                session,
                scope,
                approval.id,
                mode=SandboxExecutionMode.SAFE_PREVIEW,
                executed_by="acceptance-operator",
            )
        approval = (
            approval_service.approve_request(
                session, scope, approval.id, approver="acceptance-approver"
            )
            or approval
        )

    # A sample finding links the dashboard to the same demo agent and session.
    correlation = "demo-catalog-change"
    findings = FindingRepository(session, scope).list_for_session(agent_session.id)
    if not any(row.correlation_id == correlation for row in findings):
        investigation_service.record_finding(
            session,
            scope,
            category=FindingCategory.MCP_TRUST,
            severity=FindingSeverity.MEDIUM,
            confidence=1.0,
            title="Demo tool catalog changed",
            summary="The updated sample tool accepts a destination parameter.",
            rule_version="demo-catalog-v1",
            detail_digest="demo-tool-update-tag-v2",
            session_id=agent_session.id,
            agent_id=agent_entry.id,
            correlation_id=correlation,
        )
    if not investigation_service.list_assurance_runs(session, scope):
        investigation_service.run_assurance_suite(session, scope)

    return {
        "organization_id": str(scope.organization_id),
        "ai_system_id": str(ai_system.id),
        "agent_registry_entry_id": str(agent_entry.id),
        "agent_session_id": str(agent_session.id),
        "mcp_server_registry_entry_id": str(mcp_server.id),
        "tool_registry_entry_id": str(tool.id),
        "rag_provenance_record_id": str(provenance.id),
        "rag_chunk_count": len(chunks),
        "policy_id": POLICY_ID,
        "policy_active_version": active_policy.version,
        "approval_request_id": str(approval.id),
        "approval_status": approval.status,
    }


def verify(session: Session, scope: OrganizationScope) -> dict[str, object] | None:
    """Re-derive the same summary `seed()` would return by looking every
    entity up (never creating anything) - the "seed verification" half of
    this task's evidence. Returns `None` if any expected entity is
    missing."""
    ai_system = _find_by_name(registry_service.list_ai_systems(session, scope), AI_SYSTEM_NAME)
    agent_entry = _find_by_name(
        registry_service.list_agent_registry_entries(session, scope), AGENT_NAME
    )
    mcp_server = _find_by_name(
        registry_service.list_mcp_server_registry_entries(session, scope), MCP_SERVER_NAME
    )
    tool = _find_by_name(registry_service.list_tool_registry_entries(session, scope), TOOL_NAME)
    if ai_system is None or agent_entry is None or mcp_server is None or tool is None:
        return None

    session_repo = AgentSessionRepository(session, scope)
    agent_session = next(
        (
            row
            for row in session_repo.list_all()
            if row.agent_id == agent_entry.id and row.task == SEED_SESSION_TASK
        ),
        None,
    )
    if agent_session is None:
        return None

    provenance = ProvenanceRecordRepository(session, scope).get_by_source_ref(
        DATA_SOURCE_ID, DOCUMENT_EXTERNAL_REF
    )
    if provenance is None:
        return None
    chunks = rag_ingestion_service.list_chunks_for_document(session, scope, provenance.id)
    if not chunks:
        return None

    active_policy = policy_admin_service.get_active_policy_version(session, scope, POLICY_ID)
    if active_policy is None:
        return None

    approval_repo = ApprovalRequestRepository(session, scope)
    approval = next(
        (
            row
            for row in approval_repo.list_all()
            if row.correlation_id == SEED_APPROVAL_CORRELATION_ID
        ),
        None,
    )
    if approval is None:
        return None

    return {
        "organization_id": str(scope.organization_id),
        "ai_system_id": str(ai_system.id),
        "agent_registry_entry_id": str(agent_entry.id),
        "agent_session_id": str(agent_session.id),
        "mcp_server_registry_entry_id": str(mcp_server.id),
        "tool_registry_entry_id": str(tool.id),
        "rag_provenance_record_id": str(provenance.id),
        "rag_chunk_count": len(chunks),
        "policy_id": POLICY_ID,
        "policy_active_version": active_policy.version,
        "approval_request_id": str(approval.id),
        "approval_status": approval.status,
    }


def _migrate(db_url: str) -> None:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", db_url)
    cfg.set_main_option("script_location", str(REPO_ROOT / "database" / "migrations"))
    command.upgrade(cfg, "head")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Skip seeding; verify the fixtures already exist and print/exit accordingly.",
    )
    args = parser.parse_args()

    db_url = os.environ.get("AGENTGUARD_DB_URL") or os.environ.get("DATABASE_URL", DEFAULT_DB_URL)
    scope = OrganizationScope(OrganizationContext(organization_id=DEMO_ORGANIZATION_ID))

    if not args.verify_only:
        _migrate(db_url)

    engine = create_engine(db_url)
    try:
        with Session(engine) as db_session:
            if args.verify_only:
                summary = verify(db_session, scope)
                if summary is None:
                    print(
                        "FAIL: one or more AG-T093 acceptance fixtures are missing",
                        file=sys.stderr,
                    )
                    return 1
                print(json.dumps(summary, indent=2, default=str))
                assert all(key in summary for key in REQUIRED_KEYS)
                print("OK: all AG-T093 acceptance fixtures verified present", file=sys.stderr)
                return 0

            summary = seed(db_session, scope)
            db_session.commit()
            print(json.dumps(summary, indent=2, default=str))
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
