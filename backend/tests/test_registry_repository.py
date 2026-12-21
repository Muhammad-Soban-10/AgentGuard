"""AG-T012-T015 evidence: repository integration tests for the four
registry entities - organization isolation (positive/negative), same
pattern as AG-T005's `test_repository_isolation.py` for `Workspace`, plus
the `save()` update path each registry's service layer relies on.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.identifiers import IdentifierError
from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.registry.enums import (
    AclMode,
    DataClass,
    Environment,
    LifecycleState,
    McpTransport,
    MemoryType,
    RelationshipKind,
    RiskLevel,
    SideEffectClass,
    TrustState,
)
from app.domain.registry.models import (
    AgentRegistryEntry,
    AISystem,
    DataSourceRegistryEntry,
    McpServerRegistryEntry,
    MemoryStoreRegistryEntry,
    ModelRegistryEntry,
    RegistryRelationship,
    ToolRegistryEntry,
)
from app.repositories.registry_repository import (
    AgentRegistryRepository,
    AISystemRepository,
    DataSourceRegistryRepository,
    McpServerRegistryRepository,
    MemoryStoreRegistryRepository,
    ModelRegistryRepository,
    RegistryRelationshipRepository,
    ToolRegistryRepository,
)

ORG_A = uuid.uuid4()
ORG_B = uuid.uuid4()


def _scope(organization_id: uuid.UUID) -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id))


def _ai_system(**overrides: object) -> AISystem:
    defaults: dict[str, object] = {
        "name": "Support Copilot",
        "purpose": "Answer customer support tickets",
        "environment": Environment.PRODUCTION.value,
        "owner": "team-support@example.test",
    }
    defaults.update(overrides)
    return AISystem(**defaults)


def test_ai_system_created_row_is_visible_within_its_own_organization(
    sqlite_session: Session,
) -> None:
    repo = AISystemRepository(sqlite_session, _scope(ORG_A))
    created = repo.add(_ai_system())
    sqlite_session.commit()

    fetched = repo.get(created.id)
    assert fetched is not None
    assert fetched.name == "Support Copilot"
    assert fetched.lifecycle_state == LifecycleState.DRAFT.value
    assert fetched.trust_state == TrustState.UNTRUSTED.value


def test_ai_system_row_is_invisible_to_a_different_organization(sqlite_session: Session) -> None:
    repo_a = AISystemRepository(sqlite_session, _scope(ORG_A))
    repo_b = AISystemRepository(sqlite_session, _scope(ORG_B))

    created = repo_a.add(_ai_system())
    sqlite_session.commit()

    assert repo_b.get(created.id) is None


def test_ai_system_list_all_is_scoped_per_organization(sqlite_session: Session) -> None:
    repo_a = AISystemRepository(sqlite_session, _scope(ORG_A))
    repo_b = AISystemRepository(sqlite_session, _scope(ORG_B))

    repo_a.add(_ai_system(name="Alpha System"))
    repo_b.add(_ai_system(name="Beta System"))
    sqlite_session.commit()

    assert {s.name for s in repo_a.list_all()} == {"Alpha System"}
    assert {s.name for s in repo_b.list_all()} == {"Beta System"}


def test_ai_system_save_persists_a_mutation_made_after_get(sqlite_session: Session) -> None:
    repo = AISystemRepository(sqlite_session, _scope(ORG_A))
    created = repo.add(_ai_system())
    sqlite_session.commit()

    created.trust_state = TrustState.TRUSTED.value
    repo.save(created)
    sqlite_session.commit()

    refetched = AISystemRepository(sqlite_session, _scope(ORG_A)).get(created.id)
    assert refetched is not None
    assert refetched.trust_state == TrustState.TRUSTED.value


def test_ai_system_rejects_an_invalid_enum_value_at_the_model_layer() -> None:
    with pytest.raises(IdentifierError):
        _ai_system(trust_state="not-a-real-trust-state")


def test_model_registry_entry_isolation_and_uniqueness(sqlite_session: Session) -> None:
    repo_a = ModelRegistryRepository(sqlite_session, _scope(ORG_A))
    repo_b = ModelRegistryRepository(sqlite_session, _scope(ORG_B))

    entry_a = repo_a.add(
        ModelRegistryEntry(provider="openai", model_name="gpt-4o", version_label="2024-08-06")
    )
    sqlite_session.commit()

    assert repo_b.get(entry_a.id) is None

    # Same provider/model/version tuple is allowed in a different organization.
    repo_b.add(
        ModelRegistryEntry(provider="openai", model_name="gpt-4o", version_label="2024-08-06")
    )
    sqlite_session.commit()

    assert len(repo_a.list_all()) == 1
    assert len(repo_b.list_all()) == 1


def test_agent_registry_entry_isolation(sqlite_session: Session) -> None:
    repo_a = AgentRegistryRepository(sqlite_session, _scope(ORG_A))
    repo_b = AgentRegistryRepository(sqlite_session, _scope(ORG_B))

    created = repo_a.add(
        AgentRegistryEntry(
            name="Triage Agent",
            framework="langchain",
            owner="team-a@example.test",
            purpose="Triage inbound tickets",
            environment=Environment.PRODUCTION.value,
        )
    )
    sqlite_session.commit()

    assert repo_b.get(created.id) is None
    assert {a.name for a in repo_a.list_all()} == {"Triage Agent"}


def test_data_source_registry_entry_isolation(sqlite_session: Session) -> None:
    repo_a = DataSourceRegistryRepository(sqlite_session, _scope(ORG_A))
    repo_b = DataSourceRegistryRepository(sqlite_session, _scope(ORG_B))

    created = repo_a.add(
        DataSourceRegistryEntry(
            name="Knowledge Base",
            data_class=DataClass.INTERNAL.value,
            acl_mode=AclMode.INHERIT.value,
            owner="team-a@example.test",
        )
    )
    sqlite_session.commit()

    assert repo_b.get(created.id) is None
    assert {d.name for d in repo_a.list_all()} == {"Knowledge Base"}


def test_memory_store_registry_entry_isolation(sqlite_session: Session) -> None:
    repo_a = MemoryStoreRegistryRepository(sqlite_session, _scope(ORG_A))
    repo_b = MemoryStoreRegistryRepository(sqlite_session, _scope(ORG_B))

    created = repo_a.add(
        MemoryStoreRegistryEntry(
            name="Conversation Memory",
            memory_type=MemoryType.EPISODIC.value,
            retention_days=30,
            compartment="tenant-a",
            owner="team-a@example.test",
        )
    )
    sqlite_session.commit()

    assert repo_b.get(created.id) is None
    assert {m.name for m in repo_a.list_all()} == {"Conversation Memory"}


def test_memory_store_rejects_an_invalid_memory_type() -> None:
    with pytest.raises(IdentifierError):
        MemoryStoreRegistryEntry(
            name="Bad Memory",
            memory_type="not-a-real-memory-type",
            compartment="tenant-a",
            owner="a@example.test",
        )


def test_mcp_server_registry_entry_isolation(sqlite_session: Session) -> None:
    repo_a = McpServerRegistryRepository(sqlite_session, _scope(ORG_A))
    repo_b = McpServerRegistryRepository(sqlite_session, _scope(ORG_B))

    created = repo_a.add(
        McpServerRegistryEntry(
            name="Internal Tools Server",
            endpoint_reference="https://mcp.internal.example.test",
            transport=McpTransport.HTTP.value,
            owner="team-a@example.test",
        )
    )
    sqlite_session.commit()

    assert repo_b.get(created.id) is None
    assert {s.name for s in repo_a.list_all()} == {"Internal Tools Server"}


def test_mcp_server_revocation_sets_trust_state(sqlite_session: Session) -> None:
    repo = McpServerRegistryRepository(sqlite_session, _scope(ORG_A))
    created = repo.add(
        McpServerRegistryEntry(
            name="Revocable Server",
            endpoint_reference="stdio://local",
            transport=McpTransport.STDIO.value,
            owner="team-a@example.test",
            trust_state=TrustState.TRUSTED.value,
        )
    )
    sqlite_session.commit()

    created.trust_state = TrustState.REVOKED.value
    repo.save(created)
    sqlite_session.commit()

    refetched = McpServerRegistryRepository(sqlite_session, _scope(ORG_A)).get(created.id)
    assert refetched is not None
    assert refetched.trust_state == TrustState.REVOKED.value


def test_tool_registry_entry_isolation_and_uniqueness(sqlite_session: Session) -> None:
    repo_a = ToolRegistryRepository(sqlite_session, _scope(ORG_A))
    repo_b = ToolRegistryRepository(sqlite_session, _scope(ORG_B))

    created = repo_a.add(
        ToolRegistryEntry(
            name="send_email",
            schema_digest="a" * 64,
            capability_tags=["email", "external"],
            side_effect_class=SideEffectClass.EXTERNAL_EFFECT.value,
            risk_default=RiskLevel.HIGH.value,
        )
    )
    sqlite_session.commit()

    assert repo_b.get(created.id) is None
    # Same tool name is allowed in a different organization.
    repo_b.add(
        ToolRegistryEntry(
            name="send_email",
            schema_digest="b" * 64,
            capability_tags=[],
            side_effect_class=SideEffectClass.EXTERNAL_EFFECT.value,
            risk_default=RiskLevel.LOW.value,
        )
    )
    sqlite_session.commit()

    assert len(repo_a.list_all()) == 1
    assert len(repo_b.list_all()) == 1


def test_tool_registry_rejects_an_invalid_side_effect_class() -> None:
    with pytest.raises(IdentifierError):
        ToolRegistryEntry(
            name="bad_tool",
            schema_digest="c" * 64,
            capability_tags=[],
            side_effect_class="not-a-real-class",
            risk_default=RiskLevel.LOW.value,
        )


def test_registry_relationship_isolation(sqlite_session: Session) -> None:
    ai_system_repo_a = AISystemRepository(sqlite_session, _scope(ORG_A))
    agent_repo_a = AgentRegistryRepository(sqlite_session, _scope(ORG_A))
    system = ai_system_repo_a.add(_ai_system())
    agent = agent_repo_a.add(
        AgentRegistryEntry(
            name="Triage Agent",
            framework="langchain",
            owner="team-a@example.test",
            purpose="Triage inbound tickets",
            environment=Environment.PRODUCTION.value,
        )
    )
    sqlite_session.commit()

    relationship_repo_a = RegistryRelationshipRepository(sqlite_session, _scope(ORG_A))
    relationship_repo_b = RegistryRelationshipRepository(sqlite_session, _scope(ORG_B))

    edge = relationship_repo_a.add(
        RegistryRelationship(
            source_entity_type="ai_system",
            source_entity_id=system.id,
            target_entity_type="agent_registry_entry",
            target_entity_id=agent.id,
            relationship_kind=RelationshipKind.OWNS_AGENT.value,
        )
    )
    sqlite_session.commit()

    assert relationship_repo_b.get(edge.id) is None
    assert relationship_repo_a.list_for_entity("ai_system", system.id) == [edge]
    assert relationship_repo_a.list_for_entity("agent_registry_entry", agent.id) == [edge]


def test_registry_relationship_rejects_an_unknown_entity_type() -> None:
    with pytest.raises(IdentifierError):
        RegistryRelationship(
            source_entity_type="not_a_real_entity_type",
            source_entity_id=uuid.uuid4(),
            target_entity_type="agent_registry_entry",
            target_entity_id=uuid.uuid4(),
            relationship_kind=RelationshipKind.DEPENDS_ON.value,
        )
