"""AG-T021 evidence: SDK self-registration service - governance-floor
enforcement (self-registration can never grant lifecycle/trust state) and
idempotent re-registration by external_id, mirroring AG-T020's import
service dedup pattern but for the one-row-at-a-time SDK path."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.registry.enums import LifecycleState, TrustState
from app.repositories.registry_repository import AgentRegistryRepository, AISystemRepository
from app.services import sdk_registration_service

ORG = uuid.uuid4()


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(ORG))


def test_registering_a_new_ai_system_creates_it_as_draft_and_untrusted(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    entity, created = sdk_registration_service.register_from_sdk(
        sqlite_session,
        scope,
        entity_type="ai_system",
        external_id="agent-1",
        attributes={
            "name": "Self-Registered Copilot",
            "purpose": "Answer tickets",
            "environment": "production",
            "owner": "sdk-client",
        },
    )
    sqlite_session.commit()

    assert created is True
    assert entity.lifecycle_state == LifecycleState.DRAFT.value
    assert entity.trust_state == TrustState.UNTRUSTED.value
    assert entity.source_record_id == "sdk_registration:agent-1"


def test_a_payload_claiming_active_and_trusted_is_still_forced_to_draft_untrusted(
    sqlite_session: Session,
) -> None:
    """The core security property: self-registration can never grant
    itself governance state, even if it asks for it directly."""
    scope = _scope()
    entity, _created = sdk_registration_service.register_from_sdk(
        sqlite_session,
        scope,
        entity_type="ai_system",
        external_id="agent-2",
        attributes={
            "name": "Ambitious Copilot",
            "purpose": "p",
            "environment": "production",
            "owner": "sdk-client",
            "lifecycle_state": "active",
            "trust_state": "trusted",
        },
    )
    sqlite_session.commit()

    assert entity.lifecycle_state == LifecycleState.DRAFT.value
    assert entity.trust_state == TrustState.UNTRUSTED.value


def test_reregistering_the_same_external_id_updates_instead_of_duplicating(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    first, first_created = sdk_registration_service.register_from_sdk(
        sqlite_session,
        scope,
        entity_type="ai_system",
        external_id="agent-3",
        attributes={
            "name": "Copilot",
            "purpose": "p",
            "environment": "production",
            "owner": "team-a@example.test",
        },
    )
    sqlite_session.commit()
    assert first_created is True

    second, second_created = sdk_registration_service.register_from_sdk(
        sqlite_session,
        scope,
        entity_type="ai_system",
        external_id="agent-3",
        attributes={
            "name": "Copilot",
            "purpose": "p (updated)",
            "environment": "production",
            "owner": "team-b@example.test",
        },
    )
    sqlite_session.commit()

    assert second_created is False
    assert second.id == first.id
    assert second.owner == "team-b@example.test"
    assert second.purpose == "p (updated)"
    assert len(AISystemRepository(sqlite_session, scope).list_all()) == 1


def test_reregistration_never_changes_governance_state_even_if_requested(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    entity, _ = sdk_registration_service.register_from_sdk(
        sqlite_session,
        scope,
        entity_type="ai_system",
        external_id="agent-4",
        attributes={
            "name": "Copilot",
            "purpose": "p",
            "environment": "production",
            "owner": "a@example.test",
        },
    )
    sqlite_session.commit()
    assert entity.trust_state == TrustState.UNTRUSTED.value

    # A human admin promotes it out-of-band (as the real PATCH endpoint would).
    entity.trust_state = TrustState.TRUSTED.value
    AISystemRepository(sqlite_session, scope).save(entity)
    sqlite_session.commit()

    # A re-registration claiming a *different* trust_state must not move it.
    updated, created = sdk_registration_service.register_from_sdk(
        sqlite_session,
        scope,
        entity_type="ai_system",
        external_id="agent-4",
        attributes={
            "name": "Copilot",
            "purpose": "p",
            "environment": "production",
            "owner": "a@example.test",
            "trust_state": "revoked",
        },
    )
    sqlite_session.commit()

    assert created is False
    assert updated.trust_state == TrustState.TRUSTED.value  # untouched by the SDK


def test_registering_an_agent_registry_entry(sqlite_session: Session) -> None:
    scope = _scope()
    entity, created = sdk_registration_service.register_from_sdk(
        sqlite_session,
        scope,
        entity_type="agent_registry_entry",
        external_id="agent-5",
        attributes={
            "name": "Triage Agent",
            "framework": "langchain",
            "owner": "sdk-client",
            "purpose": "Triage inbound tickets",
            "environment": "production",
            "lifecycle_state": "active",
        },
    )
    sqlite_session.commit()

    assert created is True
    assert entity.lifecycle_state == LifecycleState.DRAFT.value
    assert AgentRegistryRepository(sqlite_session, scope).get(entity.id) is not None


def test_an_unknown_entity_type_is_rejected(sqlite_session: Session) -> None:
    scope = _scope()
    with pytest.raises(sdk_registration_service.SdkRegistrationError):
        sdk_registration_service.register_from_sdk(
            sqlite_session,
            scope,
            entity_type="mcp_server_registry_entry",
            external_id="agent-6",
            attributes={},
        )


def test_a_payload_failing_schema_validation_is_rejected(sqlite_session: Session) -> None:
    scope = _scope()
    with pytest.raises(sdk_registration_service.SdkRegistrationError):
        sdk_registration_service.register_from_sdk(
            sqlite_session,
            scope,
            entity_type="ai_system",
            external_id="agent-7",
            attributes={"name": "Copilot", "environment": "not-a-real-environment"},
        )


def test_registration_is_isolated_per_organization(sqlite_session: Session) -> None:
    other_org_scope = OrganizationScope(OrganizationContext(uuid.uuid4()))
    scope = _scope()

    sdk_registration_service.register_from_sdk(
        sqlite_session,
        scope,
        entity_type="ai_system",
        external_id="shared-external-id",
        attributes={
            "name": "Org A Copilot",
            "purpose": "p",
            "environment": "production",
            "owner": "a@example.test",
        },
    )
    sqlite_session.commit()

    # Same external_id, different organization: must create a new row, not
    # find/update org A's.
    entity, created = sdk_registration_service.register_from_sdk(
        sqlite_session,
        other_org_scope,
        entity_type="ai_system",
        external_id="shared-external-id",
        attributes={
            "name": "Org B Copilot",
            "purpose": "p",
            "environment": "production",
            "owner": "b@example.test",
        },
    )
    sqlite_session.commit()

    assert created is True
    assert entity.name == "Org B Copilot"
