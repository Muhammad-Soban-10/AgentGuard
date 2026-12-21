"""AG-T061 evidence: memory compartment model tests."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.identifiers import IdentifierError
from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.memory_security.enums import MemoryTier
from app.services.memory_security_service import (
    create_compartment,
    get_compartment,
    list_compartments_for_task,
)


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def test_a_compartment_round_trips_through_create_and_get(sqlite_session: Session) -> None:
    scope = _scope()
    store_id = uuid.uuid4()

    created = create_compartment(
        sqlite_session,
        scope,
        memory_store_registry_entry_id=store_id,
        tier=MemoryTier.SHORT_TERM.value,
        task_id="task-1",
        owner="team-agents",
        name="scratchpad",
    )

    fetched = get_compartment(sqlite_session, scope, created.id)
    assert fetched is not None
    assert fetched.memory_store_registry_entry_id == store_id
    assert fetched.tier == MemoryTier.SHORT_TERM.value
    assert fetched.task_id == "task-1"


def test_every_tier_is_a_valid_compartment_tier(sqlite_session: Session) -> None:
    scope = _scope()
    for tier in MemoryTier:
        created = create_compartment(
            sqlite_session,
            scope,
            memory_store_registry_entry_id=uuid.uuid4(),
            tier=tier.value,
            task_id="task-1",
            owner="team-agents",
            name=f"compartment-{tier.value}",
        )
        assert created.tier == tier.value


def test_creating_a_compartment_with_an_unknown_tier_raises(sqlite_session: Session) -> None:
    with pytest.raises(IdentifierError, match="tier"):
        create_compartment(
            sqlite_session,
            _scope(),
            memory_store_registry_entry_id=uuid.uuid4(),
            tier="bogus-tier",
            task_id="task-1",
            owner="team-agents",
            name="scratchpad",
        )


def test_list_compartments_for_task_returns_only_that_tasks_compartments(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    create_compartment(
        sqlite_session,
        scope,
        memory_store_registry_entry_id=uuid.uuid4(),
        tier=MemoryTier.SHORT_TERM.value,
        task_id="task-a",
        owner="team-agents",
        name="a-1",
    )
    create_compartment(
        sqlite_session,
        scope,
        memory_store_registry_entry_id=uuid.uuid4(),
        tier=MemoryTier.LONG_TERM.value,
        task_id="task-b",
        owner="team-agents",
        name="b-1",
    )

    task_a = list_compartments_for_task(sqlite_session, scope, "task-a")

    assert len(task_a) == 1
    assert task_a[0].name == "a-1"


def test_a_compartment_created_in_one_organization_is_not_visible_to_another(
    sqlite_session: Session,
) -> None:
    scope_one = _scope()
    scope_two = _scope()

    created = create_compartment(
        sqlite_session,
        scope_one,
        memory_store_registry_entry_id=uuid.uuid4(),
        tier=MemoryTier.SHARED.value,
        task_id="task-1",
        owner="team-agents",
        name="shared-notes",
    )

    assert get_compartment(sqlite_session, scope_two, created.id) is None
