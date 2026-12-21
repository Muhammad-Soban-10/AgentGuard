"""AG-T019 evidence: relationship graph service tests - graph queries
(both directions) and referential-integrity checks (an edge referencing an
unknown or cross-organization entity is rejected, never silently created)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.registry.enums import Environment, RelationshipKind
from app.domain.registry.models import AgentRegistryEntry, AISystem
from app.repositories.registry_repository import AgentRegistryRepository, AISystemRepository
from app.services import graph_service

ORG_A = uuid.uuid4()
ORG_B = uuid.uuid4()


def _scope(organization_id: uuid.UUID = ORG_A) -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id))


def _system(session: Session, scope: OrganizationScope, name: str = "Support Copilot") -> AISystem:
    return AISystemRepository(session, scope).add(
        AISystem(
            name=name,
            purpose="Answer tickets",
            environment=Environment.PRODUCTION.value,
            owner="team-a@example.test",
        )
    )


def _agent(
    session: Session, scope: OrganizationScope, name: str = "Triage Agent"
) -> AgentRegistryEntry:
    return AgentRegistryRepository(session, scope).add(
        AgentRegistryEntry(
            name=name,
            framework="langchain",
            owner="team-a@example.test",
            purpose="Triage inbound tickets",
            environment=Environment.PRODUCTION.value,
        )
    )


def test_create_relationship_between_two_existing_entities(sqlite_session: Session) -> None:
    scope = _scope()
    system = _system(sqlite_session, scope)
    agent = _agent(sqlite_session, scope)
    sqlite_session.commit()

    edge = graph_service.create_relationship(
        sqlite_session,
        scope,
        source_entity_type="ai_system",
        source_entity_id=system.id,
        target_entity_type="agent_registry_entry",
        target_entity_id=agent.id,
        relationship_kind=RelationshipKind.OWNS_AGENT.value,
    )
    sqlite_session.commit()

    assert edge.source_entity_id == system.id
    assert edge.target_entity_id == agent.id


def test_graph_query_returns_edges_touching_the_entity_in_either_direction(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    system = _system(sqlite_session, scope)
    agent = _agent(sqlite_session, scope)
    sqlite_session.commit()

    graph_service.create_relationship(
        sqlite_session,
        scope,
        source_entity_type="ai_system",
        source_entity_id=system.id,
        target_entity_type="agent_registry_entry",
        target_entity_id=agent.id,
        relationship_kind=RelationshipKind.OWNS_AGENT.value,
    )
    sqlite_session.commit()

    from_source = graph_service.list_relationships_for_entity(
        sqlite_session, scope, "ai_system", system.id
    )
    from_target = graph_service.list_relationships_for_entity(
        sqlite_session, scope, "agent_registry_entry", agent.id
    )
    assert len(from_source) == 1
    assert len(from_target) == 1
    assert from_source[0].id == from_target[0].id


def test_create_relationship_rejects_an_unknown_target_entity(sqlite_session: Session) -> None:
    scope = _scope()
    system = _system(sqlite_session, scope)
    sqlite_session.commit()

    with pytest.raises(graph_service.GraphError):
        graph_service.create_relationship(
            sqlite_session,
            scope,
            source_entity_type="ai_system",
            source_entity_id=system.id,
            target_entity_type="agent_registry_entry",
            target_entity_id=uuid.uuid4(),
            relationship_kind=RelationshipKind.OWNS_AGENT.value,
        )


def test_create_relationship_rejects_a_cross_organization_entity(sqlite_session: Session) -> None:
    scope_a = _scope(ORG_A)
    scope_b = _scope(ORG_B)
    system_a = _system(sqlite_session, scope_a)
    agent_b = _agent(sqlite_session, scope_b)
    sqlite_session.commit()

    with pytest.raises(graph_service.GraphError):
        graph_service.create_relationship(
            sqlite_session,
            scope_a,
            source_entity_type="ai_system",
            source_entity_id=system_a.id,
            target_entity_type="agent_registry_entry",
            target_entity_id=agent_b.id,
            relationship_kind=RelationshipKind.OWNS_AGENT.value,
        )


def test_create_relationship_rejects_an_entity_type_mismatch(sqlite_session: Session) -> None:
    """A real id that exists, but under a different entity_type than claimed,
    must fail the same way an unknown id does - never resolve against the
    wrong table."""
    scope = _scope()
    system = _system(sqlite_session, scope)
    sqlite_session.commit()

    with pytest.raises(graph_service.GraphError):
        graph_service.create_relationship(
            sqlite_session,
            scope,
            source_entity_type="agent_registry_entry",  # system.id is an ai_system, not an agent
            source_entity_id=system.id,
            target_entity_type="ai_system",
            target_entity_id=system.id,
            relationship_kind=RelationshipKind.DEPENDS_ON.value,
        )
