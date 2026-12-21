"""AG-T012-T015 evidence: registry service orchestration tests, including
AG-T014's "change-history" requirement - `apply_tracked_changes` is the one
shared mechanism behind every registry's audit trail, so this exercises it
directly (in-memory, no database) and `test_registry_change_history.py`
proves the same thing end-to-end through the agent registry's HTTP API.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.registry.enums import Environment, LifecycleState, McpTransport, TrustState
from app.domain.registry.models import AgentRegistryEntry, AISystem, McpServerRegistryEntry
from app.repositories.registry_repository import (
    AgentRegistryRepository,
    AISystemRepository,
    McpServerRegistryRepository,
    RegistryChangeEventRepository,
)
from app.services import registry_service

ORG = uuid.uuid4()


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(ORG))


def test_update_ai_system_records_a_change_event_for_a_tracked_field(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    instance = AISystemRepository(sqlite_session, scope).add(
        AISystem(
            name="Support Copilot",
            purpose="Answer tickets",
            environment=Environment.PRODUCTION.value,
            owner="team-a@example.test",
        )
    )
    sqlite_session.commit()
    original_version = instance.version

    updated = registry_service.update_ai_system(
        sqlite_session,
        scope,
        instance,
        {"trust_state": TrustState.TRUSTED.value},
        changed_by="admin@example.test",
    )
    sqlite_session.commit()

    assert updated.trust_state == TrustState.TRUSTED.value
    assert updated.version == original_version + 1

    events = RegistryChangeEventRepository(sqlite_session, scope).list_for_entity(instance.id)
    assert len(events) == 1
    assert events[0].field == "trust_state"
    assert events[0].old_value == TrustState.UNTRUSTED.value
    assert events[0].new_value == TrustState.TRUSTED.value
    assert events[0].changed_by == "admin@example.test"


def test_update_ai_system_does_not_record_an_event_when_the_value_is_unchanged(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    instance = AISystemRepository(sqlite_session, scope).add(
        AISystem(
            name="Support Copilot",
            purpose="Answer tickets",
            environment=Environment.PRODUCTION.value,
            owner="team-a@example.test",
            trust_state=TrustState.TRUSTED.value,
        )
    )
    sqlite_session.commit()

    registry_service.update_ai_system(
        sqlite_session,
        scope,
        instance,
        {"trust_state": TrustState.TRUSTED.value},  # same value as already set
        changed_by="admin@example.test",
    )
    sqlite_session.commit()

    events = RegistryChangeEventRepository(sqlite_session, scope).list_for_entity(instance.id)
    assert events == []


def test_update_ai_system_does_not_record_untracked_field_changes(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    instance = AISystemRepository(sqlite_session, scope).add(
        AISystem(
            name="Support Copilot",
            purpose="Answer tickets",
            environment=Environment.PRODUCTION.value,
            owner="team-a@example.test",
        )
    )
    sqlite_session.commit()

    registry_service.update_ai_system(
        sqlite_session,
        scope,
        instance,
        {"purpose": "Answer tickets and escalate"},  # not a tracked field
        changed_by="admin@example.test",
    )
    sqlite_session.commit()

    events = RegistryChangeEventRepository(sqlite_session, scope).list_for_entity(instance.id)
    assert events == []


def test_agent_change_history_returns_events_in_creation_order(sqlite_session: Session) -> None:
    scope = _scope()
    agent = AgentRegistryRepository(sqlite_session, scope).add(
        AgentRegistryEntry(
            name="Triage Agent",
            framework="langchain",
            owner="team-a@example.test",
            purpose="Triage inbound tickets",
            environment=Environment.PRODUCTION.value,
        )
    )
    sqlite_session.commit()

    registry_service.update_agent_registry_entry(
        sqlite_session,
        scope,
        agent,
        {"lifecycle_state": LifecycleState.PENDING_REVIEW.value},
        changed_by="alice@example.test",
    )
    sqlite_session.commit()
    registry_service.update_agent_registry_entry(
        sqlite_session,
        scope,
        agent,
        {"lifecycle_state": LifecycleState.APPROVED.value},
        changed_by="bob@example.test",
    )
    sqlite_session.commit()

    history = registry_service.agent_change_history(sqlite_session, scope, agent.id)

    assert [event.new_value for event in history] == [
        LifecycleState.PENDING_REVIEW.value,
        LifecycleState.APPROVED.value,
    ]
    assert [event.changed_by for event in history] == ["alice@example.test", "bob@example.test"]
    assert agent.version == 3  # 1 at creation, +1 per update


def test_change_history_is_isolated_per_organization(sqlite_session: Session) -> None:
    org_b = uuid.uuid4()
    scope_a = _scope()
    scope_b = OrganizationScope(OrganizationContext(org_b))

    agent_a = AgentRegistryRepository(sqlite_session, scope_a).add(
        AgentRegistryEntry(
            name="Agent A",
            framework="langchain",
            owner="team-a@example.test",
            purpose="A",
            environment=Environment.PRODUCTION.value,
        )
    )
    sqlite_session.commit()
    registry_service.update_agent_registry_entry(
        sqlite_session,
        scope_a,
        agent_a,
        {"lifecycle_state": LifecycleState.APPROVED.value},
        changed_by="alice@example.test",
    )
    sqlite_session.commit()

    # A different organization's change-event repository never sees org A's events,
    # even by (impossible in practice, but worth proving) entity id collision.
    assert registry_service.agent_change_history(sqlite_session, scope_b, agent_a.id) == []


def test_revoking_an_mcp_server_records_a_change_event(sqlite_session: Session) -> None:
    """AG-T017's "revocation tests" evidence: revocation is a trust_state
    transition to REVOKED, tracked by the same shared audit-trail mechanism
    every other registry update uses."""
    scope = _scope()
    server = McpServerRegistryRepository(sqlite_session, scope).add(
        McpServerRegistryEntry(
            name="Internal Tools Server",
            endpoint_reference="https://mcp.internal.example.test",
            transport=McpTransport.HTTP.value,
            owner="team-a@example.test",
            trust_state=TrustState.TRUSTED.value,
        )
    )
    sqlite_session.commit()

    registry_service.update_mcp_server_registry_entry(
        sqlite_session,
        scope,
        server,
        {"trust_state": TrustState.REVOKED.value},
        changed_by="security-team@example.test",
    )
    sqlite_session.commit()

    assert server.trust_state == TrustState.REVOKED.value
    history = registry_service.mcp_server_change_history(sqlite_session, scope, server.id)
    assert len(history) == 1
    assert history[0].field == "trust_state"
    assert history[0].old_value == TrustState.TRUSTED.value
    assert history[0].new_value == TrustState.REVOKED.value
    assert history[0].changed_by == "security-team@example.test"
